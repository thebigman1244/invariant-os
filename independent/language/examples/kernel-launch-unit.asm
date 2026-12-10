.kobject2
.global launch_admit
.global launch_catalog
.extern image_start
.extern native_validate
.extern process_guest_start
.extern process_guest_end
.extern native_bad_entry
.extern native_bad_entry_end
.extern native_status
.extern native_status_end
.extern native_overflow
.extern native_overflow_end
.extern init_start
.extern init_end
.extern receiver_start
.extern receiver_end
.extern sender_start
.extern sender_end
.extern fault_service_start
.extern fault_service_end

.include "kernel/launch-probe-profile.inc"
.include "kernel/launch.inc"
