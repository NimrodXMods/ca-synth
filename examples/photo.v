// The photo is the sensor value at the moment the button goes down.
module top(input take_photo_button_pressed, input sensor, output reg photo);
  always @(posedge take_photo_button_pressed) photo <= sensor;
endmodule
