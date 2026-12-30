#!/bin/sh
# Create a small certificate authority for one WhyFlagged collector and its apps.
# Usage: sh remote/make-certs.sh <folder> <collector hostname> [<app machine name>...]
# Run it again to add machines. Existing certificates are never overwritten.
set -eu
umask 077

fail() { echo "make-certs: $1" >&2; exit 1; }

[ $# -ge 2 ] || fail "usage: sh remote/make-certs.sh <folder> <collector hostname> [<app machine name>...]"
command -v openssl >/dev/null || fail "openssl is required"
folder=$1
host=$2
shift 2
for name in "$host" "$@"; do
    case $name in
        ''|-*|.*|*[!a-z0-9.-]*) fail "use lowercase letters, digits, dots and hyphens in names: '$name'" ;;
    esac
    [ "${#name}" -le 64 ] || fail "name is longer than 64 characters: '$name'"
done

mkdir -p "$folder"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT INT TERM
authority=$folder/authority

new_key() { openssl genpkey -algorithm EC -pkeyopt ec_paramgen_curve:P-256 -out "$1" 2>/dev/null; }

# issue <certificate> <key> <name> <key usage> [<subject alternative name>]
issue() {
    new_key "$work/leaf.key"
    printf '[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=%s\n' "$3" >"$work/leaf.cnf"
    {
        printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n'
        printf 'extendedKeyUsage=%s\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid\n' "$4"
        [ -z "${5:-}" ] || printf 'subjectAltName=%s\n' "$5"
    } >"$work/leaf.ext"
    openssl req -new -key "$work/leaf.key" -config "$work/leaf.cnf" -out "$work/leaf.csr"
    openssl x509 -req -sha256 -days 365 -in "$work/leaf.csr" -CA "$authority/ca.pem" -CAkey "$authority/ca.key" \
        -set_serial "0x$(openssl rand -hex 16)" -extfile "$work/leaf.ext" -out "$work/leaf.pem" 2>/dev/null
    mv "$work/leaf.key" "$2"
    mv "$work/leaf.pem" "$1"
}

if [ ! -e "$authority/ca.key" ]; then
    mkdir -p "$authority"
    new_key "$work/ca.key"
    cat >"$work/ca.cnf" <<'CONFIG'
[req]
distinguished_name=dn
x509_extensions=ca
prompt=no
[dn]
CN=WhyFlagged collector authority
[ca]
basicConstraints=critical,CA:TRUE,pathlen:0
keyUsage=critical,keyCertSign,cRLSign
subjectKeyIdentifier=hash
CONFIG
    openssl req -x509 -new -sha256 -days 1825 -key "$work/ca.key" -config "$work/ca.cnf" -out "$work/ca.pem"
    mv "$work/ca.pem" "$authority/ca.pem"
    mv "$work/ca.key" "$authority/ca.key"
    echo "Created the certificate authority in $authority"
fi

proxy=$folder/proxy
if [ -e "$authority/hostname" ] && [ "$(cat "$authority/hostname")" != "$host" ]; then
    fail "$folder belongs to $(cat "$authority/hostname"), not $host. Use another folder."
fi
echo "$host" >"$authority/hostname"
if [ ! -e "$proxy/collector.pem" ]; then
    mkdir -p "$proxy"
    cp "$authority/ca.pem" "$proxy/client-ca.pem"
    issue "$proxy/collector.pem" "$proxy/collector.key" "$host" serverAuth "DNS:$host"
    echo "Created the collector certificate in $proxy"
fi

for name in "$@"; do
    app=$folder/apps/$name
    if [ -e "$app/client.pem" ]; then
        echo "Kept the existing certificate in $app"
        continue
    fi
    mkdir -p "$app"
    cp "$authority/ca.pem" "$app/collector-ca.pem"
    issue "$app/client.pem" "$app/client.key" "$name" clientAuth
    echo "Created a certificate for $name in $app"
done
