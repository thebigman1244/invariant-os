.kobject
.global native_bad_entry
.global native_bad_entry_end
.global native_overflow
.global native_overflow_end
.global native_self_test
.global native_status
.global native_status_end
.global native_validate
.extern launch_admit
.extern vm_zero_frame
.extern process_exec
.extern frame_free
.include "boot/abi.inc"

.include "kernel/module-profile.inc"
.include "kernel/native.inc"

# Keep the final end-of-blob export inside the object.
nop
