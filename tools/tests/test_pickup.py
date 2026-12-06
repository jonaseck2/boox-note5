from booxctl.pickup import drain_per_h, focus, frame_count, summary

STATUS = ("epdctask_status[11] wf_status[99] wftask_wf_status[99] wftask_status[0] wb_status[30] "
          "wb_wf_status[0] cb_state[1] epdc_active_luts[0x0][0x0][0x0][0x1] all_frames_completed[0] "
          "frame[7080:7079:7078]")


def test_frame_count_reads_the_epdc_frame_counter():
    assert frame_count(STATUS) == 7080
    assert frame_count("") is None


def test_focus_reads_the_focused_window():
    out = "  mCurrentFocus=Window{f62b64b u0 com.android.settings/com.android.settings.Settings}\n"
    assert focus(out) == "com.android.settings/com.android.settings.Settings"
    assert focus("mCurrentFocus=null") == ""


def test_drain_per_h():
    assert drain_per_h({"t": 0, "bat": 50}, {"t": 7200, "bat": 49}) == 0.5
    assert drain_per_h(None, {"t": 7200, "bat": 49}) is None
    assert drain_per_h({"t": 0, "bat": 40}, {"t": 7200, "bat": 60}) is None   # charged in between


def test_summary_names_the_failed_checks():
    s = summary({"wake": True, "touch_driver": False, "input": True, "redraw": False})
    assert s == "pickup 2/4 ok, FAIL: touch_driver, redraw"
    assert summary({"wake": True}) == "pickup 1/1 ok"
