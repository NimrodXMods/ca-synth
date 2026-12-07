// Minimal combinational design: 2-bit half-adder style logic.
// sum  = a XOR b
// cout = a AND b
module half_adder (
    input  wire a,
    input  wire b,
    output wire sum,
    output wire cout
);
    assign sum  = a ^ b;
    assign cout = a & b;
endmodule

// Full adder built from two half adders.
// sum  = a XOR b XOR cin
// cout = (a AND b) OR (cin AND (a XOR b))
module full_adder (
    input  wire a,
    input  wire b,
    input  wire cin,
    output wire sum,
    output wire cout
);
    wire sum1;
    wire carry1;
    wire carry2;

    half_adder ha1 (
        .a   (a),
        .b   (b),
        .sum (sum1),
        .cout(carry1)
    );

    half_adder ha2 (
        .a   (sum1),
        .b   (cin),
        .sum (sum),
        .cout(carry2)
    );

    assign cout = carry1 | carry2;
endmodule

module top (
    input  wire a,
    input  wire b,
    input  wire cin,
    output wire sum,
    output wire cout
);
    full_adder fa (
        .a   (a),
        .b   (b),
        .cin (cin),
        .sum (sum),
        .cout(cout)
    );
endmodule

`ifdef __ICARUS__
module tb_top;
    reg  a;
    reg  b;
    reg  cin;
    wire sum;
    wire cout;

    integer i;
    integer errors;

    top dut (
        .a   (a),
        .b   (b),
        .cin (cin),
        .sum (sum),
        .cout(cout)
    );

    task check;
        input exp_sum;
        input exp_cout;
        begin
            #1;
            if (sum !== exp_sum || cout !== exp_cout) begin
                $display("FAIL: a=%b b=%b cin=%b => sum=%b cout=%b (expected sum=%b cout=%b)",
                         a, b, cin, sum, cout, exp_sum, exp_cout);
                errors = errors + 1;
            end
        end
    endtask

    initial begin
        errors = 0;
        $display("tb_top: running full-adder truth table");

        for (i = 0; i < 8; i = i + 1) begin
            {a, b, cin} = i[2:0];
            case (i)
                0: check(1'b0, 1'b0);
                1: check(1'b1, 1'b0);
                2: check(1'b1, 1'b0);
                3: check(1'b0, 1'b1);
                4: check(1'b1, 1'b0);
                5: check(1'b0, 1'b1);
                6: check(1'b0, 1'b1);
                7: check(1'b1, 1'b1);
            endcase
        end

        if (errors == 0)
            $display("tb_top: PASS (8/8)");
        else
            $display("tb_top: FAIL (%0d errors)", errors);

        $finish;
    end
endmodule
`endif