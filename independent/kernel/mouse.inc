# Standard three-byte PS/2 mouse packets in polled i8042 auxiliary mode.
# The keyboard workspace uses offsets 0..2. Mouse state occupies 3..7.
.equ MOUSE_READY, KBD_WORKSPACE + 3
.equ MOUSE_PACKET_SIZE, KBD_WORKSPACE + 4
.equ MOUSE_PACKET_STATUS, KBD_WORKSPACE + 5
.equ MOUSE_PACKET_X, KBD_WORKSPACE + 6
.equ MOUSE_FIRST_POLL, KBD_WORKSPACE + 7
.equ MOUSE_EVENT_VALID, 35

# keyboard_init has disabled both i8042 IRQs and configured the first port.
# Disable that port briefly to give the auxiliary reset handshake the queue.
mouse_init:
    sub rsp, 8
    mov r8, [r12 + CTX_WORKSPACE]
    mov dword ptr [r8 + MOUSE_PACKET_SIZE], 0
    mov byte ptr [r8 + MOUSE_READY], 0
    mov al, 0xad
    call keyboard_controller_command
    jc .Lmouse_init_failed
    mov al, 0xa8
    call keyboard_controller_command
    jc .Lmouse_init_failed
    mov al, 0xff
    call mouse_device_command
    jc .Lmouse_init_failed
    call mouse_wait_reply
    jc .Lmouse_init_failed
    cmp al, 0xaa
    jne .Lmouse_init_failed
    call mouse_wait_reply
    jc .Lmouse_init_failed
    test al, al                     # Standard mouse device ID.
    jne .Lmouse_init_failed
    mov al, 0xf4                    # Enable streaming after reset.
    call mouse_device_command
    jc .Lmouse_init_failed
    mov al, 0xae
    call keyboard_controller_command
    jc .Lmouse_init_failed
    mov byte ptr [r8 + MOUSE_READY], 1
    add rsp, 8
    clc
    ret
.Lmouse_init_failed:
    mov al, 0xa7
    call keyboard_controller_command
    mov al, 0xae
    call keyboard_controller_command
    add rsp, 8
    stc
    ret

# Send one byte through the auxiliary port, with bounded RESEND retries.
mouse_device_command:
    sub rsp, 8
    mov r10b, al
    mov r11d, 3
.Lmouse_device_send:
    mov al, 0xd4
    call keyboard_controller_command
    jc .Lmouse_device_failed
    mov al, r10b
    call keyboard_write_data
    jc .Lmouse_device_failed
    call mouse_wait_reply
    jc .Lmouse_device_failed
    cmp al, 0xfa
    je .Lmouse_device_done
    cmp al, 0xfe
    jne .Lmouse_device_failed
    dec r11d
    jnz .Lmouse_device_send
.Lmouse_device_failed:
    add rsp, 8
    stc
    ret
.Lmouse_device_done:
    add rsp, 8
    clc
    ret

mouse_wait_reply:
    mov ecx, KBD_WAIT_LIMIT
.Lmouse_wait_output:
    in al, KBD_STATUS
    test al, KBD_OUTPUT_FULL
    jz .Lmouse_reply_next
    test al, KBD_OUTPUT_AUX
    jz .Lmouse_reply_next
    mov ah, al
    in al, KBD_DATA
    test ah, KBD_OUTPUT_ERROR
    jz .Lmouse_reply_ok
.Lmouse_reply_next:
    pause
    loop .Lmouse_wait_output
    stc
    ret
.Lmouse_reply_ok:
    clc
    ret

# RAX is zero or an event with signed PS/2 dx and dy in bits 0..31,
# left/right/middle buttons in bits 32..34, and the validity flag at bit 35.
# A keyboard byte stays in the controller queue for the keyboard poll.
mouse_poll:
    mov r8, [r12 + CTX_WORKSPACE]
    mov ecx, KBD_DRAIN_LIMIT
.Lmouse_poll_next:
    in al, KBD_STATUS
    test al, KBD_OUTPUT_FULL
    jz .Lmouse_no_event
    test al, KBD_OUTPUT_AUX
    jz .Lmouse_no_event
    mov ah, al
    in al, KBD_DATA
    test ah, KBD_OUTPUT_ERROR
    jnz .Lmouse_packet_reset
    cmp byte ptr [r8 + MOUSE_PACKET_SIZE], 1
    je .Lmouse_packet_x
    cmp byte ptr [r8 + MOUSE_PACKET_SIZE], 2
    je .Lmouse_packet_y
    test al, 1 << 3
    jz .Lmouse_poll_continue
    mov [r8 + MOUSE_PACKET_STATUS], al
    mov byte ptr [r8 + MOUSE_PACKET_SIZE], 1
    jmp .Lmouse_poll_continue
.Lmouse_packet_x:
    mov [r8 + MOUSE_PACKET_X], al
    mov byte ptr [r8 + MOUSE_PACKET_SIZE], 2
    jmp .Lmouse_poll_continue
.Lmouse_packet_y:
    movzx edx, byte ptr [r8 + MOUSE_PACKET_STATUS]
    test edx, 0xc0                  # Discard a complete overflow packet.
    jnz .Lmouse_packet_reset
    mov byte ptr [r8 + MOUSE_PACKET_SIZE], 0
    movzx r9d, byte ptr [r8 + MOUSE_PACKET_X]
    movzx eax, al
    test edx, 1 << 4
    jz .Lmouse_dx_ready
    sub r9d, 256
.Lmouse_dx_ready:
    test edx, 1 << 5
    jz .Lmouse_dy_ready
    sub eax, 256
.Lmouse_dy_ready:
    movzx r9d, r9w
    shl eax, 16
    or eax, r9d
    and edx, 7
    shl rdx, 32
    or rax, rdx
    bts rax, MOUSE_EVENT_VALID
    ret
.Lmouse_packet_reset:
    mov byte ptr [r8 + MOUSE_PACKET_SIZE], 0
.Lmouse_poll_continue:
    dec ecx
    jnz .Lmouse_poll_next
.Lmouse_no_event:
    xor eax, eax
    ret
