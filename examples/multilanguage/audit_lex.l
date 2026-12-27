%option noyywrap noinput nounput nodefault
%{
#include <stdio.h>
static int invalid;
%}
SPACE   [ \t]+
OUTCOME (allowed|blocked)
NAME    [A-Za-z0-9_.-]{1,64}
URL     https?"://"[A-Za-z0-9:/.?&=_#%+-]{1,180}
%%
^heartbeat\r?$  { puts("{\"kind\":\"heartbeat\"}"); }
^tool{SPACE}{NAME}{SPACE}{OUTCOME}\r?$ {
    char name[65], outcome[8];
    if (sscanf(yytext, "tool %64s %7s", name, outcome) != 2) return 2;
    printf("{\"kind\":\"tool_call\",\"name\":\"%s\",\"outcome\":\"%s\"}\n", name, outcome);
}
^egress{SPACE}{URL}{SPACE}{OUTCOME}\r?$ {
    char url[190], outcome[8];
    if (sscanf(yytext, "egress %189s %7s", url, outcome) != 2) return 2;
    printf("{\"kind\":\"egress\",\"url\":\"%s\",\"outcome\":\"%s\"}\n", url, outcome);
}
\r?\n   { }
[^\n]+  { invalid = 1; }
%%
int main(void) {
    int result = yylex();
    if (invalid) fputs("Invalid audit decision line\n", stderr);
    return invalid ? 2 : result;
}
