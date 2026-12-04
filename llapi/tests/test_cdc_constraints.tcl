# SPDX-License-Identifier: GPL-2.0-or-later
# Tcl inventory checks only; these stubs are not a Quartus fitted-netlist audit.
set sdc [lindex $argv 0]
set qip [lindex $argv 1]
if {$sdc eq "" || $qip eq ""} {error "usage: test_cdc_constraints.tcl constraints.sdc files.qip"}
set fixtures {}
foreach port {0 1} {
    set prefix [format {emu|sms_llapi_bridge:llapi_bridge|llapi_snapshot_cdc:port[%d].mailbox|} $port]
    for {set bit 0} {$bit < 21} {incr bit} {lappend fixtures $prefix[format {holding[%d]} $bit]}
    for {set bit 0} {$bit < 20} {incr bit} {lappend fixtures $prefix[format {dst_data[%d]} $bit]}
    foreach leaf {dst_valid request_level captured_level arrived_meta arrived_sync returned_meta returned_sync} {
        lappend fixtures $prefix$leaf
    }
}
proc get_registers {patterns} {
    set result {}
    foreach name $::inventory {
        foreach pattern $patterns {
            # TimeQuest also returns router-created copies of a matched register,
            # even if the literal duplicate name does not match the filter.
            set original [regsub {~DUPLICATE(?:_[0-9]+)?$} $name {}]
            if {[string match $pattern $name] || [string match $pattern $original]} {
                lappend result $name;break
            }
        }
    }
    return $result
}
proc foreach_in_collection {var collection body} {uplevel 1 [list foreach $var $collection $body]}
proc get_register_info {item option} {
    if {$option ne "-name"} {error "unsupported register query"}
    return $item
}
proc set_net_delay {args} {
    if {[llength $args]!=6 || [lindex $args 0] ne "-max" || [lindex $args 1]!=8.0
        || [lindex $args 2] ne "-from" || [lindex $args 4] ne "-to"} {
        error "unexpected physical bound"
    }
    lappend ::bounded [list [lindex $args 3] [lindex $args 5]]
}
proc run {label names wanted_failure {wanted_message ""}} {
    set ::inventory $names;set ::bounded {}
    catch {namespace delete ::sms_llapi_cdc}
    set failed [catch {source $::sdc} message]
    if {$failed != $wanted_failure} {error "$label: unexpected result: $message"}
    if {$wanted_message ne "" && [string first $wanted_message $message] < 0} {
        error "$label: missing diagnostic $wanted_message: $message"
    }
    if {!$failed && ([llength $::bounded]!=46 || [llength [lsort -unique $::bounded]]!=46)} {
        error "$label: incomplete or duplicate physical coverage"
    }
}
run complete $fixtures 0
run missing_data [lreplace $fixtures 13 13] 1
run duplicate_register [concat $fixtures [list [lindex $fixtures 0]]] 1
set alias [string map [list {holding[0]} holdingA0B] [lindex $fixtures 0]]
run ambiguous_bracket_match [concat $fixtures [list $alias]] 1
foreach leaf {{holding[20]} request_level} {
    set original [format {emu|sms_llapi_bridge:llapi_bridge|llapi_snapshot_cdc:port[0].mailbox|%s} $leaf]
    set duplicate ${original}~DUPLICATE
    run router_duplicate_$leaf [concat $fixtures [list $duplicate]] 1 "ambiguous selection for $original; count=2;"
}
set missing_sync {}
foreach name $fixtures {if {![string match {*arrived_sync} $name]} {lappend missing_sync $name}}
run missing_same_clock_stage $missing_sync 1

# Evaluate the production QIP with assignment-only stubs. The protection must
# remain restricted to the mailbox entity; no global optimization is disabled.
proc set_global_assignment {args} {}
proc set_instance_assignment {args} {lappend ::mailbox_assignments $args}
set required_assignments {}
foreach {name value target} {
    ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW *
    PHYSICAL_SYNTHESIS_REGISTER_RETIMING OFF *
    PHYSICAL_SYNTHESIS_REGISTER_DUPLICATION OFF *
    PHYSICAL_SYNTHESIS_ASYNCHRONOUS_SIGNAL_PIPELINING OFF *
    PRESERVE_REGISTER ON *
    DONT_MERGE_REGISTER ON *
    SYNCHRONIZER_IDENTIFICATION FORCED arrived_meta
    SYNCHRONIZER_IDENTIFICATION FORCED returned_meta
} {
    lappend required_assignments [list -name $name $value -entity llapi_snapshot_cdc -to $target]
}
proc verify_qip {text} {
    set ::mailbox_assignments {}
    uplevel #0 $text
    if {[lsort $::mailbox_assignments] ne [lsort $::required_assignments]} {
        error "Mailbox preservation assignments missing, changed or outside the reviewed entity scope"
    }
}
set file [open $qip r]
set qip_text [read $file]
close $file
verify_qip $qip_text
foreach {label from to} {
    router_duplication ADV_NETLIST_OPT_ALLOWED OTHER_ASSIGNMENT
    preservation {PRESERVE_REGISTER ON} {PRESERVE_REGISTER OFF}
    broadened_scope {-entity llapi_snapshot_cdc} {-entity emu}
} {
    if {![catch {verify_qip [string map [list $from $to] $qip_text]}]} {
        error "$label: unsafe QIP fixture was accepted"
    }
}
puts "PASS SMS CDC Tcl inventory:46uniquephysicalbounds;missing/duplicate/ambiguous/router-copy/missing-sync-stage-reject;scoped-mailbox-QIP-guards"
