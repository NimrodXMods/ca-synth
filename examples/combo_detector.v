// combo_detected = the last 4 presses were all button A.
// The level has no clock: each press row (A or B high) is followed by a release row (both low).
// `last` (an RS latch on the buttons) remembers which button the current press is; the history h shifts `last`
// in on the release (rising edge of NOR(A, B)), when `last` has long settled - clocking on the press with
// D = button_A would race the clock. The NOR is instantiated: yosys would otherwise fold the inverter into a
// negative-edge flip-flop, which synthesis rejects. While A is held the output already counts this press.
module top(input button_A, input button_B, output combo_detected);
  reg last;
  always @* begin
    if (button_A) last = 1'b1;
    else if (button_B) last = 1'b0;
  end
  wire released;
  CA_NOR2 rel(.A(button_A), .B(button_B), .Y(released));
  reg [3:0] h;  // h[0] = the latest finished press
  always @(posedge released) h <= {h[2:0], last};
  assign combo_detected = button_A ? &h[2:0] : (~button_B & &h);
endmodule
