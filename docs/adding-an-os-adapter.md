# Adding a New OS Platform Adapter

DeskPilot discovers platform adapters through `PlatformRegistry` (`deskpilot_platform.registry`), including Python entry points in the `deskpilot.platforms` group.

## 1. Implement the Port Protocols

Create a package implementing the protocols defined in `deskpilot_core.ports`:

- `AccessibilityProvider` (`get_active_window_context`, `get_active_window_tree`)
- `ScreenCaptureProvider` (`compute_diff`, `capture_base64`, `compute_region_diff`) — you can reuse `MssScreenCapture` from `deskpilot_platform.common.capture`.
- `InputExecutor` (`execute`)
- `OverlayRenderer` (`start`, `stop`, `show_annotation`, `clear_annotations`, `set_companion_config`, `set_companion_state`, `set_companion_callbacks`) — you can reuse `TkOverlayService` or `NoopOverlayService`.
- `KillSwitchMonitor` (`start`, `stop`, `update_thresholds`, `begin_action_guard`, `end_action_guard`) — you can reuse `GlobalKillSwitchMonitor`.
- `PlatformAdapter` composing the above plus `capabilities()`, `startup()`, and `shutdown()`.

## 2. Register via Entry Point (Zero Core Edits Required)

In your external plugin's `pyproject.toml`:

```toml
[project.entry-points."deskpilot.platforms"]
wayland = "my_wayland_adapter:WaylandPlatformAdapter"
```

Users can then launch DeskPilot with:

```bash
deskpilot start --platform wayland
```
