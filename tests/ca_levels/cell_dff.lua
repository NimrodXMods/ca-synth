Import "shared/comb_level.lua"

-- One CA_DFF cell (tests/test_ca_cells_e2e.py). Ports in the cell's pin order: D C Q.
-- Each row changes one input; D only changes while it cannot be captured.
comb_level[[
conn out 1 d
conn out 1 c
conn in 1 q
test 0 0 2 initial state undefined
test 0 1 0 C rises: Q <- 0
test 1 1 0 D changes while C=1: hold
test 1 0 0 C falls: hold
test 1 1 1 C rises: Q <- 1
test 0 1 1 D changes while C=1: hold
test 0 0 1 C falls: hold
test 1 0 1 D changes while C=0: hold
test 0 0 1 D changes while C=0: hold
test 0 1 0 C rises: Q <- 0
test 0 0 0 C falls: hold
test 1 0 0 D changes while C=0: hold
test 1 1 1 C rises: Q <- 1
test 1 0 1 C falls: hold
test 1 1 1 C rises with D=Q: Q stays 1
test 1 0 1 C falls: hold
test 0 0 1 D changes while C=0: hold
test 0 1 0 C rises: Q <- 0
]]
