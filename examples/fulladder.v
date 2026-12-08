module top(input cin, input a, input b, output sum_a_b, output carry_out);
  assign sum_a_b = a ^ b ^ cin;
  assign carry_out = (a & b) | (cin & (a ^ b));
endmodule
