# Check shared catalog offsets during the bootstrap assembly.

.macro verify_launch_slot identity, label
    .if (\label - launch_catalog) != (\identity * 16)
        .error "executable ID does not match its catalog slot"
    .endif
.endm

verify_launch_slot IMAGE_VOLUME_IVX, .Llaunch_slot_IMAGE_VOLUME_IVX
verify_launch_slot IMAGE_PROCESS_PROBE, .Llaunch_slot_IMAGE_PROCESS_PROBE
verify_launch_slot IMAGE_NATIVE_BAD_ENTRY, .Llaunch_slot_IMAGE_NATIVE_BAD_ENTRY
verify_launch_slot IMAGE_NATIVE_STATUS, .Llaunch_slot_IMAGE_NATIVE_STATUS
verify_launch_slot IMAGE_NATIVE_OVERFLOW, .Llaunch_slot_IMAGE_NATIVE_OVERFLOW
verify_launch_slot IMAGE_SCHEDULE_INIT, .Llaunch_slot_IMAGE_SCHEDULE_INIT
verify_launch_slot IMAGE_RECEIVER, .Llaunch_slot_IMAGE_RECEIVER
verify_launch_slot IMAGE_SENDER, .Llaunch_slot_IMAGE_SENDER
verify_launch_slot IMAGE_FAULT_SERVICE, .Llaunch_slot_IMAGE_FAULT_SERVICE
verify_launch_slot IMAGE_CONSOLE, .Llaunch_slot_IMAGE_CONSOLE
verify_launch_slot IMAGE_EDITOR, .Llaunch_slot_IMAGE_EDITOR
verify_launch_slot IMAGE_SURFACE_INIT, .Llaunch_slot_IMAGE_SURFACE_INIT
verify_launch_slot IMAGE_SURFACE_PEER, .Llaunch_slot_IMAGE_SURFACE_PEER
verify_launch_slot IMAGE_SURFACE_INPUT_INIT, .Llaunch_slot_IMAGE_SURFACE_INPUT_INIT
verify_launch_slot IMAGE_SURFACE_INPUT_PEER, .Llaunch_slot_IMAGE_SURFACE_INPUT_PEER
verify_launch_slot IMAGE_NET_INIT, .Llaunch_slot_IMAGE_NET_INIT
verify_launch_slot IMAGE_NET_PEER, .Llaunch_slot_IMAGE_NET_PEER
verify_launch_slot IMAGE_DESKTOP, .Llaunch_slot_IMAGE_DESKTOP

.if (.Llaunch_catalog_end - launch_catalog) != ((IMAGE_DESKTOP + 1) * 16)
    .error "invalid executable catalog size"
.endif
.purgem verify_launch_slot
