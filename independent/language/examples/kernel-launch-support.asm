.kobject
.global process_guest_start
.global process_guest_end
.global init_start
.global init_end
.global receiver_start
.global receiver_end
.global sender_start
.global sender_end
.global fault_service_start
.global fault_service_end
.global vm_zero_frame
.global process_exec
.global frame_free

# The test pack supplies the exact spans from the bootstrap kernel.
# The launch probe checks admission and never runs these payloads.
process_guest_start: .incbin "catalog/process_guest_start.bin"
process_guest_end:
init_start: .incbin "catalog/init_start.bin"
init_end:
receiver_start: .incbin "catalog/receiver_start.bin"
receiver_end:
sender_start: .incbin "catalog/sender_start.bin"
sender_end:
fault_service_start: .incbin "catalog/fault_service_start.bin"
fault_service_end:

# These unrelated native.inc dependencies must fail if called by mistake.
vm_zero_frame:
    stc
    ret
process_exec:
    stc
    ret
frame_free:
    stc
    ret
