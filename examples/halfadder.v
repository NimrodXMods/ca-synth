module top(input a, input b, output sum_a_b, output carry);
  assign sum_a_b = a ^ b;
  assign carry = a & b;
endmodule
