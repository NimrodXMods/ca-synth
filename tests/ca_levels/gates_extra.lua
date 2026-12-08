Import "shared/comb_level.lua"

-- Ports in the order of the gates_extra e2e test: a b y_or y_nor y_xnor y_buf y_one
comb_level[[
conn out 1 a
conn out 1 b
conn in 1 y_or
conn in 1 y_nor
conn in 1 y_xnor
conn in 1 y_buf
conn in 1 y_one
test 0 0 0 1 1 0 1
test 1 0 1 0 0 1 1
test 0 1 1 0 0 0 1
test 1 1 1 0 1 1 1
]]
