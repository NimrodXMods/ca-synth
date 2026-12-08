// techmap: the flip-flops and latches `dfflegalize` leaves (rising-edge D flip-flops, positive-enable D latches)
// to the CA sequential cells declared in ca_cells_lib.v.

module \$_DFF_P_ (input D, input C, output Q);
  CA_DFF _TECHMAP_REPLACE_ (.D(D), .C(C), .Q(Q));
endmodule

module \$_DLATCH_P_ (input D, input E, output Q);
  CA_DLATCH _TECHMAP_REPLACE_ (.D(D), .E(E), .Q(Q));
endmodule
