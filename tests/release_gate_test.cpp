#include <cassert>
#include <cstdint>
#include <iostream>
#include "controller_logic.h"
int main() {
    ReleaseGate gate;
    using S = Squeeze;
    assert(!gate.update(0, false, S::STRONG).ready);
    assert(!gate.update(20, true, S::NONE).ready);
    assert(!gate.update(119, true, S::NONE).ready);
    assert(gate.update(120, true, S::NONE).ready);
    assert(gate.update(140, false, S::LIGHT).held == S::LIGHT);
    assert(gate.update(160, false, S::STRONG).held == S::STRONG);
    assert(gate.update(180, false, S::NONE).held == S::STRONG);
    assert(gate.update(200, true, S::NONE).completed == S::NONE);
    assert(gate.update(300, true, S::NONE).completed == S::STRONG);
    assert(gate.update(320, true, S::NONE).completed == S::NONE);
    gate.reset();
    assert(!gate.update(400, false, S::STRONG).ready);
    assert(!gate.update(420, true, S::NONE).ready);
    assert(!gate.update(480, false, S::STRONG).ready);
    assert(!gate.update(500, true, S::NONE).ready);
    assert(gate.update(600, true, S::NONE).ready);
    assert(gate.update(620, false, S::LIGHT).held == S::LIGHT);
    assert(gate.update(640, true, S::NONE).completed == S::NONE);
    assert(gate.update(740, true, S::NONE).completed == S::LIGHT);
    gate.reset();
    assert(!gate.update(UINT32_MAX - 50, true, S::NONE).ready);
    assert(gate.update(49, true, S::NONE).ready);
    std::cout << "Release gate tests passed\n";
}
