.kobject2
.global target
.global target_end
.global worker

target: .long 0x32564b49
worker:
    mov eax, 73
    ret
target_end:
