#include <iostream>

int main() {
    // Emit fictional decisions for the audit CLI.
    std::cout << R"({"kind":"heartbeat"})" << '\n'
              << R"({"kind":"tool_call","name":"inventory.read","outcome":"allowed"})" << '\n'
              << R"({"kind":"egress","url":"https://inventory.example.test/items","outcome":"allowed"})" << '\n'
              << R"({"kind":"tool_call","name":"inventory.write","outcome":"blocked"})" << '\n'
              << R"({"kind":"egress","url":"https://unapproved.example.test/items","outcome":"blocked"})" << '\n';
    return std::cout ? 0 : 1;
}
