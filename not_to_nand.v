// Replace Yosys generic NOT cells with NAND(a, a).
(* techmap_celltype = "$_NOT_" *)
module not_to_nand(input A, output Y);
  $_NAND_ _TECHMAP_REPLACE_ (
    .A(A),
    .B(A),
    .Y(Y)
  );
endmodule