Import "shared/comb_level.lua"

-- One CA_RSLATCH cell (tests/test_ca_cells_e2e.py). Ports in the cell's pin order: S R Q.
-- S=R=1 is never applied.
comb_level[[
conn out 1 s
conn out 1 r
conn in 1 q
test 0 0 2 initial state undefined
test 0 1 0 R=1: reset
test 0 0 0 hold
test 1 0 1 S=1: set
test 0 0 1 hold
test 0 1 0 R=1: reset
test 0 0 0 hold
test 0 1 0 R=1 again: stays 0
test 0 0 0 hold
test 1 0 1 S=1: set
test 0 0 1 hold
test 1 0 1 S=1 again: stays 1
test 0 0 1 hold
]]
