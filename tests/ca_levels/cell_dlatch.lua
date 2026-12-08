Import "shared/comb_level.lua"

-- One CA_DLATCH cell (tests/test_ca_cells_e2e.py). Ports in the cell's pin order: D E Q.
comb_level[[
conn out 1 d
conn out 1 e
conn in 1 q
test 0 0 2 initial state undefined
test 0 1 0 E=1: transparent, Q = D = 0
test 1 1 1 E=1: Q follows D
test 0 1 0 E=1: Q follows D
test 1 1 1 E=1: Q follows D
test 1 0 1 E falls: hold 1
test 0 0 1 E=0: hold
test 1 0 1 E=0: hold
test 0 0 1 E=0: hold
test 0 1 0 E rises: Q = D = 0
test 0 0 0 E falls: hold 0
test 1 0 0 E=0: hold
test 0 0 0 E=0: hold
test 1 0 0 E=0: hold
test 1 1 1 E rises: Q = D = 1
test 1 0 1 E falls: hold 1
test 0 0 1 E=0: hold
]]
