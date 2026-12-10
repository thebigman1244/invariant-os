.kobject
.global launch_admit
.global vm_zero_frame
.global process_exec
.global frame_free

# Only the original leaf validator runs in this probe. These satisfy
# unused native.inc imports without providing kernel services.
launch_admit:
    mov rax, -38
    ret
vm_zero_frame:
    stc
    ret
process_exec:
    stc
    ret
frame_free:
    stc
    ret
