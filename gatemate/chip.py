#
#  prjpeppercorn -- GateMate FPGAs Bitstream Documentation and Tools
#
#  Copyright (C) 2024  The Project Peppercorn Authors.
#
#  Permission to use, copy, modify, and/or distribute this software for any
#  purpose with or without fee is hereby granted, provided that the above
#  copyright notice and this permission notice appear in all copies.
#
#  THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
#  WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
#  MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
#  ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
#  WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
#  ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
#  OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
#

import die
import os
from die import Die, Location, Connection
from dataclasses import dataclass
from typing import List, Dict, FrozenSet, Optional
from timing import decompress_timing

DATABASE_VERSION = 1.15

# WA bank pin whitelists for CCGM1A2:
# All A0..A8 and B0..B8 are on die 1A except B3, which is assigned to die 1B.
WA_BANK_1A_PINS = {f"A{i}" for i in range(9)} | ({f"B{i}" for i in range(9)} - {"B3"})
WA_BANK_1B_PINS = {"B3"}

@dataclass(eq=True, order=True)
class Pad:
    x : int
    y : int
    name : str
    bel : str
    function : str
    bank : int
    flags : int
    ddr : Location

@dataclass
class Bank:
    die : str
    bank: str
    pins: Optional[FrozenSet[str]] = None  # None means all pins; otherwise a set like {"A5","A6","B0"}
    
    def __post_init__(self):
        if self.pins is None:
            return
        if isinstance(self.pins, str):
            # Treat a single string as a single pin name, not an iterable of characters
            self.pins = frozenset({self.pins})
        else:
            self.pins = frozenset(self.pins)

@dataclass
class TimingDelay:
    min : int
    typ : int
    max : int

    def __add__(self, other):
        if not isinstance(other, TimingDelay):
            return NotImplemented
        return TimingDelay(self.min + other.min, self.typ + other.typ, self.max + other.max)

    def __sub__(self, other):
        if not isinstance(other, TimingDelay):
            return NotImplemented
        return TimingDelay(self.min - other.min, self.typ - other.typ, self.max - other.max)

@dataclass
class Timing:
    rise : TimingDelay
    fall : TimingDelay

    def __add__(self, other):
        if not isinstance(other, Timing):
            return NotImplemented
        return Timing(self.rise + other.rise, self.fall + other.fall)

    def __sub__(self, other):
        if not isinstance(other, Timing):
            return NotImplemented
        return Timing(self.rise - other.rise, self.fall - other.fall)

@dataclass
class Chip:
    name : str
    die_width : int
    die_height : int
    dies : Dict[str,Die]
    packages: Dict[str,Dict[str, List[Bank]]]
    not_exist: Dict[str,List[str]]

    def max_row(self):
        return self.die_height * die.num_rows() - 3

    def max_col(self):
        return self.die_width * die.num_cols() - 3

    def get_tile_types(self,x,y):
        x_pos = (x + 2) % die.num_cols() - 2
        y_pos = (y + 2) % die.num_rows() - 2
        return die.get_tile_types(x_pos,y_pos)

    def get_tile_type(self,x,y):
        x_pos = (x + 2) % die.num_cols() - 2
        y_pos = (y + 2) % die.num_rows() - 2
        return die.get_tile_type(x_pos,y_pos)
    
    def get_tile_info(self,x,y):
        x_pos = (x + 2) % die.num_cols() - 2
        y_pos = (y + 2) % die.num_rows() - 2
        x_die = (x + 2) // die.num_cols()
        y_die = (y + 2) // die.num_rows()
        die_num = x_die + y_die * self.die_width
        return die.get_tile_info(die_num, x_pos, y_pos)

    def create_conn(self, conn, src_x,src_y, src, dst_x, dst_y, dst, delay="del_dummy"):
        key_val = f"{src_x}/{src_y}/{src}"
        key  = Connection(src_x, src_y, src, "",   False)
        item = Connection(dst_x, dst_y, dst, delay,True)
        if key_val not in conn:
            conn[key_val] = list()
            conn[key_val].append(key)
        conn[key_val].append(item)

    def get_connections(self):
        conn = dict()
        for d in self.dies.values():
            d.create_in_die_connections(conn)
        if self.name=="CCGM1A2":
            for x in range(27, 163):
                if x == 27:
                    # only 7 signals only from bottom of upper to top of lower
                    p_range = range(2, 9)
                else:
                    p_range = range(1, 9)

                for p in p_range:
                    plane = f"{p:02d}"
                    offset_y = 132 + 2
                    sbb_y = -1 + offset_y if x % 2 == 1 else 0 + offset_y
                    sbt_y = 129 if x % 2 == 1 else 130

                    self.create_conn(conn, x, sbb_y, f"{die.get_sb_type(x,sbb_y-offset_y)}.P{plane}.Y4", x, sbt_y, f"{die.get_sb_type(x,sbt_y)}.P{plane}.D2_4_D2D", delay="del_D2D")

                    if x > 27 and (x != 28 or p > 4):
                        # no connection for 27, and for 28 just 4 signals from lower to upper
                        if x > 160:
                            self.create_conn(conn, x, sbt_y, f"{die.get_sb_type(x,sbt_y)}.P{plane}.Y2",  x, sbb_y, f"{die.get_sb_type(x,sbb_y-offset_y)}.P{plane}.D2_2_D2D", delay="del_D2D")
                        else:
                            self.create_conn(conn, x, 131, f"TES.MDIE2.P{p}",  x, sbb_y, f"{die.get_sb_type(x,sbb_y-offset_y)}.P{plane}.D2_2_D2D", delay="del_D2D")
        return conn.items()
    
    def get_packages(self):
        return self.packages

    def get_bank_number(self, bank):
        match bank:
            case 'N1' : return 0
            case 'N2' : return 1
            case 'E1' : return 2
            case 'E2' : return 3
            case 'W1' : return 4
            case 'W2' : return 5
            case 'S1' : return 6
            case 'S2' : return 7
            case 'S3' : return 8
            case _ : return -1

    def get_package_pads(self, package):
        pads = []
        pkg = self.packages[package]
        not_exist = self.not_exist[package]
        for name, banks in pkg.items():
            for bank in banks:
                for p in ["A","B"]:
                    for num in range(9):
                        pin_id = f"{p}{num}"
                        # Skip if this bank only covers specific pins and this isn't one
                        if bank.pins is not None and pin_id not in bank.pins:
                            continue
                        d = self.dies[bank.die]
                        ddr = d.ddr_i[bank.bank]
                        loc = d.io_pad_names[bank.bank][p][num]
                        pad_name = f"IO_{name}_{p}{num}"
                        flags = 0
                        # mark clock sources
                        if bank.bank == "W2" and p == "A" and num in [5,6,7,8]:
                            flags = 8-num+1 # will be 1-4 for different clock sources
                        if pad_name not in not_exist:
                            pads.append(Pad(loc.x + d.offset_x,loc.y + d.offset_y,pad_name,"IOSEL","",self.get_bank_number(bank.bank),flags,ddr))
        return pads

CCGM1_DEVICES = {
    "CCGM1A1":  Chip("CCGM1A1", 1, 1, {
                    "1A" : Die("1A", 0, 0)
                }, {
                    "FBGA324" : {
                        "EA" : [ Bank("1A", "N1") ],
                        "EB" : [ Bank("1A", "N2") ],
                        "NA" : [ Bank("1A", "E1") ],
                        "NB" : [ Bank("1A", "E2") ],
                        "WA" : [ Bank("1A", "S3") ],
                        "WB" : [ Bank("1A", "S1") ],
                        "WC" : [ Bank("1A", "S2") ],
                        "SA" : [ Bank("1A", "W1") ],
                        "SB" : [ Bank("1A", "W2") ]
                    }
                }, { # non existing pins
                    "FBGA324" : []
                }),
    "CCGM1A2":  Chip("CCGM1A2", 1, 2, {
                    "1A" : Die("1A", 0, 0),
                    "1B" : Die("1B", 0, 1)
                }, {
                    "FBGA324" : {
                        "EA" : [ Bank("1B", "N1") ],
                        "EB" : [ Bank("1B", "N2") ],
                        "NA" : [ Bank("1A", "E1"), Bank("1B", "E1") ],
                        "NB" : [ Bank("1A", "E2") ],
                        "WA" : [ Bank("1A", "S3", WA_BANK_1A_PINS), Bank("1B", "S3", WA_BANK_1B_PINS) ],
                        "WB" : [ Bank("1A", "N1"), Bank("1B", "S1") ],
                        "WC" : [ Bank("1A", "S2") ],
                        "SA" : [ Bank("1A", "W1") ],
                        "SB" : [ Bank("1A", "W2"), Bank("1B", "W2") ]
                    }
                }, { # non existing pins
                    "FBGA324" : []
                }),
    "CCGM1A4":  Chip("CCGM1A4", 2, 2, {
                    "1A" : Die("1A", 0, 0),
                    "1B" : Die("1B", 0, 1),
                    "2A" : Die("2A", 1, 0),
                    "2B" : Die("2B", 1, 1)
                }, {
                    "FBGA324" : {
                        "EA" : [ Bank("1B", "N1") ],
                        "EB" : [ Bank("1B", "N2") ],
                        "NA" : [ Bank("1A", "E1"), Bank("1B", "E1"), Bank("2A", "E1"), Bank("2B", "E1") ],
                        "NB" : [ Bank("2A", "N1"), Bank("2B", "S1") ],
                        "WA" : [ Bank("1A", "S3") ],
                        "WB" : [ Bank("1A", "N1"), Bank("1B", "S1") ],
                        "WC" : [ Bank("1A", "S2") ],
                        "SA" : [ Bank("1A", "W1") ],
                        "SB" : [ Bank("1A", "W2"), Bank("1B", "W2"), Bank("2A", "W2"), Bank("2B", "W2") ]
                    }
                }, { # non existing pins
                    "FBGA324" : [
                                 "IO_SB_A0","IO_SB_B0",
                                 "IO_SB_A1","IO_SB_B1",
                                 "IO_SB_A2","IO_SB_B2",
                                 "IO_SB_A3","IO_SB_B3"
                                ]
                }),
}

def get_version():
    return DATABASE_VERSION

def get_all_devices():
    return CCGM1_DEVICES

def get_device(name):
    return CCGM1_DEVICES[name]

def convert_delay(d):
    return Timing(TimingDelay(d.rise.min, d.rise.typ, d.rise.max), TimingDelay(d.fall.min, d.fall.typ, d.fall.max))

def convert_delay_val(d):
    return Timing(TimingDelay(d.min, d.typ, d.max), TimingDelay(d.min, d.typ, d.max))

def convert_ram_delay(d):
    return Timing(TimingDelay(d.time1.min, d.time1.typ, d.time1.max), TimingDelay(d.time2.min, d.time2.typ, d.time2.max))

def check_dly_available():
    current_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.exists(os.path.join(current_dir, "..", "delay", "cc_worst_spd_dly.dly"))

# Delay of one die-to-die connection in ps (not part of the .dly files), including the TES mux.
# typ: verified on multiple CCGM1A2 at room temperature. best/worst: NOT measured, scaled from simulated corners.
# NOTE: The D2D connection (n-well + n+ diffusion) gets SLOWER when hot, about +6 % from 25 to 105 C at 1.0V.
#       The logic gets faster: worst_*.dly is extracted at -40 C, best_*.dly at 125 C. The D2D values are therefore
#       the opposite corners: worst = 125 C, best = -40 C. A path over the die boundary adds two extremes that never
#       occur together. Pessimistic for setup and for hold.
D2D_DELAY = {
    "best_lpr":  2100, "best_eco":  1800, "best_spd":  1700,
    "typ_lpr":   4000, "typ_eco":   3400, "typ_spd":   3150,
    "worst_lpr": 7300, "worst_eco": 6300, "worst_spd": 5800,
}

def get_timings(name):
    val = dict()
    d2d = D2D_DELAY[name]
    current_dir = os.path.dirname(os.path.abspath(__file__))
    timing_data = decompress_timing(os.path.join(current_dir, "..", "delay", f"cc_{name}_dly.dly"))

    for i1 in range(4):  # [1..4]
        for i2 in range(8):  # [1..8]
            for i3 in range(4):  # [1..4]
                for i4 in range(12):  # [1..12]
                    for i5 in range(5):  # [0..4]
                        for i6 in range(8):  # [0..7]
                            d = timing_data.SB_del_tile_arr[i1][i2][i3][i4][i5][i6]
                            if d.rise.min == 123456: # not connected
                                continue
                            x = i2+1
                            y = i3+1
                            y = 2*y if (x % 2 == 0) else 2*y-1
                            name = f"sb_del_t{i1+1}_x{x}_y{y}_p{i4+1}_d{i5}_s{i6}"
                            val[name] = convert_delay(d)

    for i1 in range(2):  # [1..2]
        for i2 in range(8):  # [1..8]
            for i3 in range(8):  # [1..8]
                for i4 in range(12):  # [1..12]
                    for i5 in range(8):  # [0..7]
                        d = timing_data.IM_del_tile_arr[i1][i2][i3][i4][i5]
                        if d.rise.min == 123456: # not connected
                            continue
                        name = f"im_x{i2+1}_y{i3+1}_p{i4+1}_d{i5}_path{i1+1}"
                        val[name] = convert_delay(d)

    for i1 in range(8):  # [1..8]
        for i2 in range(8):  # [1..8]
            for i3 in range(4):  # [9..12]
                for i4 in range(4):  # [0..3]
                    d = timing_data.OM_del_tile_arr[i1][i2][i3][i4]
                    if d.rise.min == 123456: # not connected
                        continue
                    name = f"om_x{i1+1}_y{i2+1}_p{i3+9}_d{i4}"
                    val[name] = convert_delay(d)

    cnt_ccy1 = 1
    cnt_cpy1 = 1
    cnt_pcy1 = 1
    cnt_ppy1 = 1
    for i1 in range(10):  # [0..9]
        for i2 in range(19):  # [1..19]
            for i3 in range(10):  # [1..10]
                d = timing_data.CPE_del_tile_arr[i1][i2][i3]
                if d.name == "CPE": # not used
                    continue
                # These are wrong names in timing database
                # and need fixing
                if d.name == "_ROUTING_CINY2_COUTY":
                    d.name = "_ROUTING_CINY2_COUTY2"
                if d.name == "_ROUTING_PINY2_POUTY":
                    d.name = "_ROUTING_PINY2_POUTY2"
                if d.name == "_ADDF2Y1_CINY1_COUTY":
                    d.name = "_ADDF2Y1_CINY1_COUTY1"

                if d.name == "_ROUTING_CINY1_COUTY":
                    if cnt_ccy1 == 1:
                        d.name = "_ROUTING_CINY1_COUTY1"
                        cnt_ccy1 = 2
                    else:
                        d.name = "_ROUTING_CINY1_COUTY2"
                        cnt_ccy1 = 1
                if d.name == "_ROUTING_CINY1_POUTY":
                    if cnt_cpy1 == 1:
                        d.name = "_ROUTING_CINY1_POUTY1"
                        cnt_cpy1 = 2
                    else:
                        d.name = "_ROUTING_CINY1_POUTY2"
                        cnt_cpy1 = 1
                if d.name == "_ROUTING_PINY1_COUTY":
                    if cnt_pcy1 == 1:
                        d.name = "_ROUTING_PINY1_COUTY1"
                        cnt_pcy1 = 2
                    else:
                        d.name = "_ROUTING_PINY1_COUTY2"
                        cnt_pcy1 = 1
                if d.name == "_ROUTING_PINY1_POUTY":
                    if cnt_ppy1 == 1:
                        d.name = "_ROUTING_PINY1_POUTY1"
                        cnt_ppy1 = 2
                    else:
                        d.name = "_ROUTING_PINY1_POUTY2"
                        cnt_ppy1 = 1
                val[d.name] = convert_delay(d.val)

#    for i1 in range(165):  # [-2..162]
#        for i2 in range(4):  # [1..4]
#            for i3 in range(12):  # [1..12]
#                for i4 in range(5):  # [0..4]
#                    for i5 in range(8):  # [0..7]
#                        d = timing_data.SB_del_rim_arr[i1][i2][i3][i4][i5]
#                        if d.rise.min == 123456: # not connected
#                            continue
#                        name = f"sb_rim_xy{i1-2}_s{i2+1}_p{i3+1}_d{i4}_s{i5}"
#                        val[name] = convert_delay(d)
#
#
#    inputs_all = [ 'CLOCK0','CLOCK1','CLOCK2','CLOCK3',
#               'SB_P1', 'SB_P2', 'SB_P3', 'SB_P4', 'SB_P5', 'SB_P6', 'SB_P7', 'SB_P8']
#    inputs_left_bot = [ 'MDIE_P1', 'MDIE_P2', 'MDIE_P3', 'MDIE_P4', 'MDIE_P5', 'MDIE_P6', 'MDIE_P7', 'MDIE_P8' ]
#    inputs_right_top = [ 'COUTX', 'COUTY1', 'COUTY2', 'POUTX', 'POUTY1', 'POUTY2', 'RAM_O1', 'RAM_O2' ]
#    inputs_bot = [ 'P_CINY1', 'P_CINY2', 'P_PINY1', 'P_PINY2']
#    outputs_right_top = [ 'MDIE_P1', 'MDIE_P2', 'MDIE_P3', 'MDIE_P4', 'MDIE_P5', 'MDIE_P6', 'MDIE_P7', 'MDIE_P8' ]
#    outputs_left_bot = [ 'CINX', 'CINY1', 'CINY2', 'PINX', 'PINY1', 'PINY2', 'DUMMY', 'DUMMY']
#    for i1 in range(165):  # [-2..162]
#        for i2 in range(4):  # [1..4]
#            inputs = inputs_all
#            outputs = []
#            match i2:
#                case 0 | 1 : # right, top
#                    inputs += inputs_right_top
#                    inputs += [ 'DUMMY', 'DUMMY', 'DUMMY' ,'DUMMY']
#                    outputs += outputs_right_top
#                case 2: # left
#                    inputs += inputs_left_bot
#                    inputs += [ 'DUMMY', 'DUMMY', 'DUMMY' ,'DUMMY']
#                    outputs += outputs_left_bot
#                case 3: # bottom
#                    inputs += inputs_left_bot + inputs_bot
#                    outputs += outputs_left_bot
#            for i3 in range(24):  # [1..24]
#                for i4 in range(8):  # [1..8]
#                    d = timing_data.Edge_del_arr[i1][i2][i3][i4]
#                    if d.rise.min == 123456: # not connected
#                        continue
#                    name = f"edge_xy{i1-2}_s{i2+1}_{inputs[i3]}_{outputs[i4]}"
#                    val[name] = convert_delay(d)

    inputs = [ 'CLOCK0','CLOCK1','CLOCK2','CLOCK3','OUT1','OUT2','OUT3','OUT4','GPIO_IN','RESET','DDR']
    outputs = [ 'IN1','IN2','GPIO_OUT','GPIO_EN' ]

    for i1 in range(11):  # [1..11]
        for i2 in range(4):  # [1..4]
            d = timing_data.IO_SEL_del_arr[i1][i2]
            if d.rise.min == 123456: # not connected
                continue
            name = f"io_sel_{inputs[i1]}_{outputs[i2]}"
            val[name] = convert_delay(d)

    
    inputs = [ 'CLK0','CLK1','CLK2','CLK3','SER_CLK','SPI_CLK','JTAG_CLK']
    outputs = [ 'CLK_REF0','CLK_REF1','CLK_REF2','CLK_REF3' ]
    for i1 in range(7): # [1..7]
        for i2 in range(4): # [1..4]
            d = timing_data.CLKIN_del_arr[i1][i2]
            if d.rise.min == 123456: # not connected
                continue
            name = f"clkin_{inputs[i1]}_{outputs[i2]}"
            val[name] = convert_delay(d)

    inputs = [ 'CLK0_0','CLK90_0','CLK180_0','CLK270_0','CLK_REF_OUT0',
               'CLK0_1','CLK90_1','CLK180_1','CLK270_1','CLK_REF_OUT1',
               'CLK0_2','CLK90_2','CLK180_2','CLK270_2','CLK_REF_OUT2',
               'CLK0_3','CLK90_3','CLK180_3','CLK270_3','CLK_REF_OUT3',
               'USR_GLB0','USR_GLB1','USR_GLB2','USR_GLB3',
               'USR_FB0', 'USR_FB1', 'USR_FB2', 'USR_FB3' ]
    outputs = [ 'GLB0','GLB1','GLB2','GLB3',
                'CLK_FB0','CLK_FB1','CLK_FB2','CLK_FB3']
    for i1 in range(28): # [1..28]
        for i2 in range(8): # [1..8]
            d = timing_data.GLBOUT_del_arr[i1][i2]
            if d.rise.min == 123456: # not connected
                continue
            name = f"glbout_{inputs[i1]}_{outputs[i2]}"
            val[name] = convert_delay(d)
    # All feedback delays calculated are same, we just take one
    val["glbout_FEEDBACK_delay"] = val["glbout_CLK0_0_CLK_FB0"] - val["glbout_CLK0_0_GLB0"]

    inputs = ['clk_ref_i','clock_core0_i','adpll_enable_i','adpll_status_read_i','locked_steady_reset_i','autn_en_i','reset_n_i']
    outputs = ['clk_core0_o','clk_core90_o','clk_core180_o','clk_core270_o', 'pll_locked_o', 'pll_locked_steady_o']
    for i1 in range(7): # [1..7]
        for i2 in range(6): # [1..6]
            d = timing_data.PLL_del_arr[i1][i2]
            if d.rise.min == 123456: # not connected
                continue
            name = f"pll_{inputs[i1]}_{outputs[i2]}"
            val[name] = convert_delay(d)

    for i in range(1,15):
        item = timing_data.FPGA_ram_del_1.del_entry[i]
        name = "RAM_NOECC_"
        match item.key:
            case 1:
                name += f"IOPATH_{i}"
            case 2:
                name += f"SETUPHOLD_{i-3}"
            case 4:
                name += "WIDTH"
        val[name] = convert_ram_delay(timing_data.FPGA_ram_del_1.del_entry[i])
    val["RAM_NOECC_IOPATH_4"] = Timing(TimingDelay(0,0,0), TimingDelay(0,0,0))
    
    for i in range(1,16):
        item = timing_data.FPGA_ram_del_2.del_entry[i]
        name = "RAM_ECC_"
        match item.key:
            case 1:
                name += f"IOPATH_{i}"
            case 2:
                name += f"SETUPHOLD_{i-4}"
            case 4:
                name += "WIDTH"
        val[name] = convert_ram_delay(timing_data.FPGA_ram_del_2.del_entry[i])
    for i in range(1,16):
        item = timing_data.FPGA_ram_del_3.del_entry[i]
        name = "RAM_REG_"
        match item.key:
            case 1:
                name += f"IOPATH_{i}"
            case 2:
                name += f"SETUPHOLD_{i-4}"
            case 4:
                name += "WIDTH"
        val[name] = convert_ram_delay(timing_data.FPGA_ram_del_3.del_entry[i])

    #val["del_rec_0"] = convert_delay(timing_data.timing_delays.del_rec_0.val)
    val["del_min_route_SB"] = convert_delay(timing_data.timing_delays.del_min_route_SB.val)
    val["del_violation_common"] = convert_delay_val(timing_data.timing_delays.del_violation_common.val)
    val["del_dummy"] = convert_delay(timing_data.timing_delays.del_dummy.val)
    val["del_Hold_D_L"] = convert_delay_val(timing_data.timing_delays.del_Hold_D_L.val)
    val["del_Setup_D_L"] = convert_delay_val(timing_data.timing_delays.del_Setup_D_L.val)
    val["del_Hold_RAM"] = convert_delay_val(timing_data.timing_delays.del_Hold_RAM.val)
    val["del_Setup_RAM"] = convert_delay_val(timing_data.timing_delays.del_Setup_RAM.val)

    val["del_Hold_SN_RN"] = convert_delay_val(timing_data.timing_delays.del_Hold_SN_RN.val)
    val["del_Setup_SN_RN"] = convert_delay_val(timing_data.timing_delays.del_Setup_SN_RN.val)
    val["del_Hold_RN_SN"] = convert_delay_val(timing_data.timing_delays.del_Hold_RN_SN.val)
    val["del_Setup_RN_SN"] = convert_delay_val(timing_data.timing_delays.del_Setup_RN_SN.val)

    val["del_bot_couty2"] = convert_delay(timing_data.timing_delays.del_bot_couty2.val)
    val["del_bot_glb_couty2"] = convert_delay(timing_data.timing_delays.del_bot_glb_couty2.val)
    val["del_bot_SB_couty2"] = convert_delay(timing_data.timing_delays.del_bot_SB_couty2.val)
    val["del_bot_pouty2"] = convert_delay(timing_data.timing_delays.del_bot_pouty2.val)
    val["del_bot_glb_pouty2"] = convert_delay(timing_data.timing_delays.del_bot_glb_pouty2.val)
    val["del_bot_SB_pouty2"] = convert_delay(timing_data.timing_delays.del_bot_SB_pouty2.val)

    val["del_left_couty2"] = convert_delay(timing_data.timing_delays.del_left_couty2.val)
    val["del_left_glb_couty2"] = convert_delay(timing_data.timing_delays.del_left_glb_couty2.val)
    val["del_left_SB_couty2"] = convert_delay(timing_data.timing_delays.del_left_SB_couty2.val)
    val["del_left_pouty2"] = convert_delay(timing_data.timing_delays.del_left_pouty2.val)
    val["del_left_glb_pouty2"] = convert_delay(timing_data.timing_delays.del_left_glb_pouty2.val)
    val["del_left_SB_pouty2"] = convert_delay(timing_data.timing_delays.del_left_SB_pouty2.val)

    val["del_CPE_CP_Q"] = convert_delay(timing_data.timing_delays.del_CPE_CP_Q.val)
    val["del_CPE_S_Q"] = convert_delay(timing_data.timing_delays.del_CPE_S_Q.val)
    val["del_CPE_R_Q"] = convert_delay(timing_data.timing_delays.del_CPE_R_Q.val)
    val["del_CPE_D_Q"] = convert_delay(timing_data.timing_delays.del_CPE_D_Q.val)

    val["del_RAM_CLK_DO"] = convert_delay(timing_data.timing_delays.del_RAM_CLK_DO.val)

    val["del_GLBOUT_sb_big"] = convert_delay(timing_data.timing_delays.del_GLBOUT_sb_big.val)

    val["del_sb_drv"] = convert_delay(timing_data.timing_delays.del_sb_drv.val)
    val["del_sb_cpe"] = Timing(TimingDelay(10, 10, 10), TimingDelay(10, 10, 10))

    val["del_CP_carry_path"] = convert_delay(timing_data.timing_delays.del_CP_carry_path.val)
    val["del_CP_prop_path"] = convert_delay(timing_data.timing_delays.del_CP_prop_path.val)


    val["del_special_RAM_I"] = convert_delay(timing_data.timing_delays.del_special_RAM_I.val)
    val["del_RAMO_xOBF"] = convert_delay(timing_data.timing_delays.del_RAMO_xOBF.val)
    val["del_GLBOUT_IO_SEL"] = convert_delay(timing_data.timing_delays.del_GLBOUT_IO_SEL.val)

    val["del_IO_SEL_Q_out"] = convert_delay(timing_data.timing_delays.del_IO_SEL_Q_out.val)
    val["del_IO_SEL_Q_in"] = convert_delay(timing_data.timing_delays.del_IO_SEL_Q_in.val)

    val["in_delayline_per_stage"] = convert_delay(timing_data.timing_delays.in_delayline_per_stage.val)
    val["out_delayline_per_stage"] = convert_delay(timing_data.timing_delays.out_delayline_per_stage.val)

    val["del_IBF"] = convert_delay(timing_data.timing_delays.del_IBF.val)

    val["del_OBF"] = convert_delay(timing_data.timing_delays.del_OBF.val)
    val["del_r_OBF"] = convert_delay(timing_data.timing_delays.del_r_OBF.val)

    val["del_TOBF_ctrl"] = convert_delay(timing_data.timing_delays.del_TOBF_ctrl.val)

    val["del_LVDS_IBF"] = convert_delay(timing_data.timing_delays.del_LVDS_IBF.val)

    val["del_LVDS_OBF"] = convert_delay(timing_data.timing_delays.del_LVDS_OBF.val)
    val["del_ddel_LVDS_r_OBFummy"] = convert_delay(timing_data.timing_delays.del_LVDS_r_OBF.val)

    val["del_LVDS_TOBF_ctrl"] = convert_delay(timing_data.timing_delays.del_LVDS_TOBF_ctrl.val)

    val["del_CP_clkin"] = convert_delay(timing_data.timing_delays.del_CP_clkin.val)
    val["del_CP_enin"] = convert_delay(timing_data.timing_delays.del_CP_enin.val)

    val["del_D2D"] = Timing(TimingDelay(d2d,d2d,d2d), TimingDelay(d2d,d2d,d2d))

    #val["del_preplace"] = convert_delay(timing_data.timing_delays.del_preplace.val)

    cnt_comb_cy1 = 1
    cnt_comb_py1 = 1
    for i1 in range(42):  # [1..42]
        d = timing_data.timing_delays.del_CPE_timing_mod[i1]
        if d.name == "": # not used
            continue
        if d.name == "comb12_compout_COUTY":
            if cnt_comb_cy1 == 1:
                d.name = "comb12_compout_COUTY1"
                cnt_comb_cy1 = 2
            else:
                d.name = "comb12_compout_COUTY2"
                cnt_comb_cy1 = 1
        if d.name == "comb12_compout_POUTY":
            if cnt_comb_py1 == 1:
                d.name = "comb12_compout_POUTY1"
                cnt_comb_py1 = 2
            else:
                d.name = "comb12_compout_POUTY2"
                cnt_comb_py1 = 1
        val[d.name] = convert_delay(d.val)

    return val
