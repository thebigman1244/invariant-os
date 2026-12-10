.kobject2
.entry probe_entry
.global image_start
.extern target
.extern target_end
.extern worker
.extern serial_init
.extern serial_string

image_start:
    .long 0x314b5649, 1, 0, 0
probe_entry:
    cli
    cld
    call serial_init
    lea rdx, [rip + image_start]
    lea rbx, [rip + target]
    cmp dword ptr [rbx], 0x32564b49
    jne failed

    movsxd rax, dword ptr [rip + positive]
    add rax, rdx
    cmp rax, rbx
    jne failed

    movsxd rax, dword ptr [rip + negative]
    add rax, rbx
    cmp rax, rdx
    jne failed

    lea rax, [rip + target_end]
    sub rax, rbx
    cmp eax, dword ptr [rip + span]
    jne failed

    call worker
    cmp eax, 73
    jne failed

    lea rsi, [rip + passing]
    call serial_string
    mov al, 0x10
    jmp stop
failed:
    lea rsi, [rip + failing]
    call serial_string
    mov al, 0x11
stop:
    mov dx, 0xf4
    out dx, al
    hlt

positive: .long target - image_start
negative: .long image_start - target
span: .long target_end - target
passing: .incbin "messages/relocations-ok.bin"
failing: .incbin "messages/relocations-bad.bin"
