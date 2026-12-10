.kobject2
.global process_guest_start
.global process_guest_id
.global process_guest_end
.global vm_zero_frame
.global process_exec
.global frame_free

.include "kernel/process-guest-profile.inc"
.include "kernel/process-guest.inc"

# These native.inc dependencies are outside the catalog probe.
vm_zero_frame:
    stc
    ret
process_exec:
    stc
    ret
frame_free:
    stc
    ret
