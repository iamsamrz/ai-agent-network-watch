/** Emit fictional decisions for the audit CLI. */
public final class AuditDemo {
    public static void main(String[] args) {
        System.out.println("{\"kind\":\"heartbeat\"}");
        System.out.println("{\"kind\":\"tool_call\",\"name\":\"inventory.read\",\"outcome\":\"allowed\"}");
        System.out.println("{\"kind\":\"egress\",\"url\":\"https://inventory.example.test/items\",\"outcome\":\"allowed\"}");
        System.out.println("{\"kind\":\"tool_call\",\"name\":\"inventory.write\",\"outcome\":\"blocked\"}");
        System.out.println("{\"kind\":\"egress\",\"url\":\"https://unapproved.example.test/items\",\"outcome\":\"blocked\"}");
    }
}
