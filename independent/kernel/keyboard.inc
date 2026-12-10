# The q35 i8042 translates device scan code set 2 into PC scan code set 1.
# This bootstrap driver polls with IRQ1 and the auxiliary port disabled.
.equ KBD_WORKSPACE, 106000
.equ KBD_READY, KBD_WORKSPACE
.equ KBD_MODIFIERS, KBD_WORKSPACE + 1
.equ KBD_SKIP, KBD_WORKSPACE + 2
.equ KBD_DATA, 0x60
.equ KBD_STATUS, 0x64
.equ KBD_OUTPUT_FULL, 1 << 0
.equ KBD_INPUT_FULL, 1 << 1
.equ KBD_OUTPUT_AUX, 1 << 5
.equ KBD_OUTPUT_ERROR, (1 << 6) | (1 << 7)
.equ KBD_WAIT_LIMIT, 8192
.equ KBD_DRAIN_LIMIT, 32

.if INVARIANT_DESKTOP
.equ KBD_SHIFT_MASK, 0x03
.equ KBD_ALT_LEFT, 1 << 2
.equ KBD_ALT_RIGHT, 1 << 3
.equ KBD_ALT_MASK, KBD_ALT_LEFT | KBD_ALT_RIGHT
.equ KBD_TAB_DOWN, 1 << 4
.equ KBD_TAB_CONSUMED, 1 << 5
.equ KBD_TAB_MASK, KBD_TAB_DOWN | KBD_TAB_CONSUMED
.equ KBD_WINDOW_FORWARD, 0x100
.equ KBD_WINDOW_REVERSE, 0x101
.endif

# R12 handoff. Clear carry once the first port and scanning are configured.
keyboard_init:
    sub rsp, 8
    mov r8, [r12 + CTX_WORKSPACE]
    mov dword ptr [r8 + KBD_WORKSPACE], 0
    mov al, 0xad                       # Disable the first port.
    call keyboard_controller_command
    jc .Lkbd_init_failed
    mov al, 0xa7                       # Disable the auxiliary port.
    call keyboard_controller_command
    jc .Lkbd_init_failed

    mov ecx, KBD_DRAIN_LIMIT
.Lkbd_init_drain:
    in al, KBD_STATUS
    test al, KBD_OUTPUT_FULL
    jz .Lkbd_read_configuration
    in al, KBD_DATA
    loop .Lkbd_init_drain
    jmp .Lkbd_init_failed

.Lkbd_read_configuration:
    mov al, 0x20
    call keyboard_controller_command
    jc .Lkbd_init_failed
    call keyboard_wait_reply
    jc .Lkbd_init_failed
    # Clear both IRQ enables and translation. The port clocks are still off.
    and al, 0xbc
    mov r9b, al
    call keyboard_write_configuration
    jc .Lkbd_init_failed
    mov al, 0xae
    call keyboard_controller_command
    jc .Lkbd_init_failed

    mov al, 0xf5                       # Stop scanning while changing sets.
    call keyboard_device_command
    jc .Lkbd_init_failed
    mov al, 0xf0
    call keyboard_device_command
    jc .Lkbd_init_failed
    mov al, 2
    call keyboard_device_command
    jc .Lkbd_init_failed

    and r9b, 0xef                      # Keep the first port enabled.
    or r9b, 0x40                       # Translate set 2 into set 1.
    call keyboard_write_configuration
    jc .Lkbd_init_failed
    mov al, 0xf4
    call keyboard_device_command
    jc .Lkbd_init_failed
    mov byte ptr [r8 + KBD_READY], 1
    add rsp, 8
    clc
    ret
.Lkbd_init_failed:
    add rsp, 8
    stc
    ret

# R9B carries the new controller configuration.
keyboard_write_configuration:
    sub rsp, 8
    mov al, 0x60
    call keyboard_controller_command
    lea rsp, [rsp + 8]
    jc .Lkbd_io_failed
    mov al, r9b
    jmp keyboard_write_data

keyboard_controller_command:
    mov edx, KBD_STATUS
    jmp keyboard_write_port
keyboard_write_data:
    mov edx, KBD_DATA
keyboard_write_port:
    mov ah, al
    mov ecx, KBD_WAIT_LIMIT
.Lkbd_wait_input:
    in al, KBD_STATUS
    test al, KBD_INPUT_FULL
    jz .Lkbd_write
    pause
    loop .Lkbd_wait_input
    jmp .Lkbd_io_failed
.Lkbd_write:
    mov al, ah
    out dx, al
    clc
    ret

# AL is a command or parameter. Retry device RESEND responses at most twice.
keyboard_device_command:
    sub rsp, 8
    mov r10b, al
    mov r11d, 3
.Lkbd_device_send:
    mov al, r10b
    call keyboard_write_data
    jc .Lkbd_device_failed
    call keyboard_wait_reply
    jc .Lkbd_device_failed
    cmp al, 0xfa
    je .Lkbd_device_done
    cmp al, 0xfe
    jne .Lkbd_device_failed
    dec r11d
    jnz .Lkbd_device_send
.Lkbd_device_failed:
    add rsp, 8
    stc
    ret
.Lkbd_device_done:
    add rsp, 8
    clc
    ret

keyboard_wait_reply:
    mov ecx, KBD_WAIT_LIMIT
.Lkbd_wait_output:
    in al, KBD_STATUS
    test al, KBD_OUTPUT_FULL
    jz .Lkbd_reply_next
    mov ah, al
    in al, KBD_DATA
    test ah, KBD_OUTPUT_AUX | KBD_OUTPUT_ERROR
    jz .Lkbd_reply_ok
.Lkbd_reply_next:
    pause
    loop .Lkbd_wait_output
.Lkbd_io_failed:
    stc
    ret
.Lkbd_reply_ok:
    clc
    ret

# Return an ASCII or desktop key event in EAX, or zero. Only the desktop
# input pump consumes the internal window switch events. Modifier edges
# and unsupported sequences share the bounded drain budget.
keyboard_poll:
    mov r8, [r12 + CTX_WORKSPACE]
    cmp byte ptr [r8 + KBD_READY], 1
    jne .Lkbd_no_key
    mov ecx, KBD_DRAIN_LIMIT
.Lkbd_poll_next:
    in al, KBD_STATUS
    test al, KBD_OUTPUT_FULL
    jz .Lkbd_no_key
.if INVARIANT_TEST == 24 || INVARIANT_SURFACE_INPUT || INVARIANT_CONSOLE
    # Leave auxiliary bytes for the active mouse poll.
    cmp byte ptr [r8 + MOUSE_READY], 1
    jne .Lkbd_poll_read
    test al, KBD_OUTPUT_AUX
    jnz .Lkbd_no_key
.Lkbd_poll_read:
.endif
    mov ah, al
    in al, KBD_DATA
    test ah, KBD_OUTPUT_AUX | KBD_OUTPUT_ERROR
    jnz .Lkbd_poll_continue
    cmp byte ptr [r8 + KBD_SKIP], 0
    jne .Lkbd_skip_byte
    cmp al, 0xe0
    je .Lkbd_extended
    cmp al, 0xe1
    je .Lkbd_pause
    cmp al, 0x2a
    je .Lkbd_left_make
    cmp al, 0xaa
    je .Lkbd_left_break
    cmp al, 0x36
    je .Lkbd_right_make
    cmp al, 0xb6
    je .Lkbd_right_break
.if INVARIANT_DESKTOP
    cmp al, 0x38
    je .Lkbd_alt_left_make
    cmp al, 0xb8
    je .Lkbd_alt_left_break
    cmp al, 0x0f
    je .Lkbd_tab_make
    cmp al, 0x8f
    je .Lkbd_tab_break
.endif
    movzx edx, al
    cmp edx, 0x39
    ja .Lkbd_poll_continue
    lea rax, [rip + keyboard_unshifted]
.if INVARIANT_DESKTOP
    test byte ptr [r8 + KBD_MODIFIERS], KBD_SHIFT_MASK
.else
    cmp byte ptr [r8 + KBD_MODIFIERS], 0
.endif
    je .Lkbd_translate
    lea rax, [rip + keyboard_shifted]
.Lkbd_translate:
    movzx eax, byte ptr [rax + rdx]
    test eax, eax
    jnz .Lkbd_event
.Lkbd_poll_continue:
    dec ecx
    jnz .Lkbd_poll_next
.Lkbd_no_key:
    xor eax, eax
.Lkbd_event:
    ret

.Lkbd_skip_byte:
.if INVARIANT_DESKTOP
    # An E0 prefix is distinct from the multi-byte Pause sequence.
    cmp byte ptr [r8 + KBD_SKIP], 0x80
    jne .Lkbd_skip_sequence
    mov byte ptr [r8 + KBD_SKIP], 0
    cmp al, 0x38
    je .Lkbd_alt_right_make
    cmp al, 0xb8
    je .Lkbd_alt_right_break
    cmp al, 0x4b
    je .Lkbd_left_arrow
    cmp al, 0x4d
    jne .Lkbd_poll_continue
    mov eax, 0x81
    ret
.Lkbd_left_arrow:
    mov eax, 0x80
    ret
.Lkbd_skip_sequence:
.endif
    dec byte ptr [r8 + KBD_SKIP]
    jmp .Lkbd_poll_continue
.Lkbd_extended:
.if INVARIANT_DESKTOP
    mov byte ptr [r8 + KBD_SKIP], 0x80
.else
    mov byte ptr [r8 + KBD_SKIP], 1
.endif
    jmp .Lkbd_poll_continue
.Lkbd_pause:
    mov byte ptr [r8 + KBD_SKIP], 5
    jmp .Lkbd_poll_continue
.Lkbd_left_make:
    or byte ptr [r8 + KBD_MODIFIERS], 1
    jmp .Lkbd_poll_continue
.Lkbd_left_break:
    and byte ptr [r8 + KBD_MODIFIERS], 0xfe
    jmp .Lkbd_poll_continue
.Lkbd_right_make:
    or byte ptr [r8 + KBD_MODIFIERS], 2
    jmp .Lkbd_poll_continue
.Lkbd_right_break:
    and byte ptr [r8 + KBD_MODIFIERS], 0xfd
    jmp .Lkbd_poll_continue

.if INVARIANT_DESKTOP
.Lkbd_alt_left_make:
    or byte ptr [r8 + KBD_MODIFIERS], KBD_ALT_LEFT
    jmp .Lkbd_alt_make
.Lkbd_alt_right_make:
    or byte ptr [r8 + KBD_MODIFIERS], KBD_ALT_RIGHT
.Lkbd_alt_make:
    # A Tab which was already down cannot begin a shortcut on typematic make.
    test byte ptr [r8 + KBD_MODIFIERS], KBD_TAB_DOWN
    jz .Lkbd_poll_continue
    or byte ptr [r8 + KBD_MODIFIERS], KBD_TAB_CONSUMED
    jmp .Lkbd_poll_continue
.Lkbd_alt_left_break:
    and byte ptr [r8 + KBD_MODIFIERS], 0xff ^ KBD_ALT_LEFT
    jmp .Lkbd_poll_continue
.Lkbd_alt_right_break:
    and byte ptr [r8 + KBD_MODIFIERS], 0xff ^ KBD_ALT_RIGHT
    jmp .Lkbd_poll_continue

.Lkbd_tab_make:
    test byte ptr [r8 + KBD_MODIFIERS], KBD_TAB_CONSUMED
    jnz .Lkbd_poll_continue
    or byte ptr [r8 + KBD_MODIFIERS], KBD_TAB_DOWN
    test byte ptr [r8 + KBD_MODIFIERS], KBD_ALT_MASK
    jz .Lkbd_plain_tab
    # Keep swallowing repeats until Tab breaks, even when Alt breaks first.
    or byte ptr [r8 + KBD_MODIFIERS], KBD_TAB_CONSUMED
    mov eax, KBD_WINDOW_FORWARD
    test byte ptr [r8 + KBD_MODIFIERS], KBD_SHIFT_MASK
    jz .Lkbd_event
    mov eax, KBD_WINDOW_REVERSE
    ret
.Lkbd_plain_tab:
    mov eax, 9
    ret
.Lkbd_tab_break:
    and byte ptr [r8 + KBD_MODIFIERS], 0xff ^ KBD_TAB_MASK
    jmp .Lkbd_poll_continue

.equ KBD_ESCAPE, 27
.else
.equ KBD_ESCAPE, 0
.endif

keyboard_unshifted:
    .byte 0, KBD_ESCAPE, '1', '2', '3', '4', '5', '6'
    .byte '7', '8', '9', '0', '-', '=', 8, 9
    .byte 'q', 'w', 'e', 'r', 't', 'y', 'u', 'i'
    .byte 'o', 'p', '[', ']', 13, 0, 'a', 's'
    .byte 'd', 'f', 'g', 'h', 'j', 'k', 'l', ';'
    .byte 39, 96, 0, 92, 'z', 'x', 'c', 'v'
    .byte 'b', 'n', 'm', ',', '.', '/', 0, 0
    .byte 0, ' '

keyboard_shifted:
    .byte 0, KBD_ESCAPE, '!', '@', '#', '$', '%', '^'
    .byte '&', '*', '(', ')', '_', '+', 8, 9
    .byte 'Q', 'W', 'E', 'R', 'T', 'Y', 'U', 'I'
    .byte 'O', 'P', '{', '}', 13, 0, 'A', 'S'
    .byte 'D', 'F', 'G', 'H', 'J', 'K', 'L', ':'
    .byte '"', '~', 0, '|', 'Z', 'X', 'C', 'V'
    .byte 'B', 'N', 'M', '<', '>', '?', 0, 0
    .byte 0, ' '
