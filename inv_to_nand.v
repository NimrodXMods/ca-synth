// Fold genlib INV cells into NAND(a, a).
(* techmap_celltype = "inv" *)
module inv_to_nand(input a, output O);
  NAND2 _TECHMAP_REPLACE_ (
    .a(a),
    .b(a),
    .O(O)
  );
endmodule