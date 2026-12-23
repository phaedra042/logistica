; Copyright (C) 2026 phaedra042
; SPDX-License-Identifier: GPL-3.0-or-later
; LOGISTICA ULTIMA - the parts C is too slow for
        .export _speck, _sx, _sy

; zero page BASIC no longer needs
_sy     = $57           ; y: message bytes 0-3
_sx     = $5b           ; x: message bytes 4-7
rk      = $5f
cnt     = $61

        .segment "CODE"
; void __fastcall__ speck(unsigned char *roundkeys) - Speck64/128, one block
_speck: sta rk
        stx rk+1
        lda #27
        sta cnt
@round: ldx _sx                 ; x = ror(x,8) + y ^ k
        ldy #0
        clc
        lda _sx+1
        adc _sy
        eor (rk),y
        sta _sx
        iny
        lda _sx+2
        adc _sy+1
        eor (rk),y
        sta _sx+1
        iny
        lda _sx+3
        adc _sy+2
        eor (rk),y
        sta _sx+2
        iny
        txa
        adc _sy+3
        eor (rk),y
        sta _sx+3
        .repeat 3               ; y = rol(y,3) ^ x
        lda _sy+3
        asl a
        rol _sy
        rol _sy+1
        rol _sy+2
        rol _sy+3
        .endrepeat
        .repeat 4, i
        lda _sy+i
        eor _sx+i
        sta _sy+i
        .endrepeat
        lda rk
        clc
        adc #4
        sta rk
        bcc :+
        inc rk+1
:       dec cnt
        beq @done
        jmp @round
@done:  rts

; void font_on(void) - lower/upper case font, straight from the ROM
        .export _font_on
_font_on:
        lda #$17
        sta $d018
        rts

; void __fastcall__ rom_glyph(unsigned char code) - 8 bytes of ROM font to _gl
        .export _rom_glyph, _gl
_rom_glyph:
        ldx #0
        stx rk+1
        .repeat 3
        asl a
        rol rk+1
        .endrepeat
        sta rk
        lda rk+1
        ora #$d8
        sta rk+1
        sei
        lda $01
        pha
        lda #$33
        sta $01
        ldy #7
@l:     lda (rk),y
        sta _gl,y
        dey
        bpl @l
        pla
        sta $01
        cli
        rts
        .segment "BSS"
_gl:    .res 8
