# Node CSV reference

Use a node CSV when `scenario.toml` declares `[instances].source`. The
filename is relative to the TOML file. Each row represents one device installation.
The loader creates one site record and one device per row. The device profile
supplies the interfaces.

Use separate rows and distinct `site_id` values for independent devices,
even at identical coordinates. A single device with multiple interfaces uses
one row. Set interface-specific heights in `antenna_placements.toml`.
Mesh Link search currently requires distinct endpoint and candidate coordinates.

```csv
site_id,device_profile,lat,lon,terrain_elevation_m,platform_height_m,mount_height_m
b2b_lte,lte_client,-25.43,-49.32,850,30,2
b2b_wisun,wisun_remote,-25.43,-49.32,850,0,7
```

These illustrative rows use profiles from the annotated TOML. If the devices
are wired back-to-back, declare the cable as an explicit internal edge between
their interface IDs. See the [B2B example in the TOML reference](scenario.reference.toml).

| Column | Requirement and meaning |
| --- | --- |
| `device_profile` | Required by default. Must match a key in `[devices]`. Set `[instances].profile_column` to use another header. |
| `site_id` | Recommended stable ID. The SDK also accepts `position_id`, `id`, or `name`, in that order after `site_id`. When all are blank it generates `site_<row number>`, counting data rows from 1. IDs must be unique. |
| `lat`, `lon` | Geographic coordinate pair in WGS 84 degrees. |
| `x`, `y` | Projected coordinate pair. Supply `[scenario].working_crs` when using this pair alone. Give each site at least one complete pair. |
| `kind` | Optional site category. Falls back to the device profile's category, then `field`. |
| `connected` | Optional initial connectivity. Use `true` for an existing access and `false` for a device that needs connectivity. If the column is omitted, the profile value is used when present. |
| `can_route` | Optional device routing capability. If the column is omitted, the profile value is used when present. Interface relay capability is defined separately in TOML. |
| `rank` | Optional initial rank. A blank rank defaults to zero for a connected device and is unset for a floating device. A finite value sets the initial rank explicitly. |
| `terrain_elevation_m` | Optional finite terrain elevation in metres in a common vertical datum. Zero and negative values are valid. Leave blank for unknown. |
| `platform_height_m` | Optional height above terrain of the roof, tower platform or other mounting surface in metres. Must be finite and nonnegative. Blank or absent means zero. |
| `mount_height_m` | Antenna height above the platform. An interface override replaces only this distance. Aliases are `ant_h` and `antenna_height_m`. Falls back to the device profile's height when present. |
| `candidate` | Optional site flag, false by default. Mesh uses it in specific workflows. Ordinary Graph sites can omit it. |
| Other columns | Nonblank values are carried as site attributes by the SDK. |

Propagation receives the total height above terrain (platform plus mount).
For antenna geometry, add terrain elevation to that total. The two rows above
give 32 m and 7 m above terrain, or 882 m and 857 m absolute elevation.
Count each structure only once. A tower with an antenna 45 m above ground
can use a zero platform and a 45 m mount.

For patterned gain, two known terrain elevations take precedence over the
signed link elevation from Features. With neither source the planner assumes
level terrain. To fill missing terrain values in memory, call
`await graph.prepare_terrain_elevations(geo)` on the Python GraphPlanner.
Export instance records to persist them. A terrain sample never sets platform height.

For a site named `gateway`, the SDK creates device `gateway:d0` and
interfaces `gateway:d0:i0`, `gateway:d0:i1`, and so on in profile order.
Explicit candidate edges and per-interface overrides refer to the interface
ID. Attached equipment refers to the device ID.

```csv
site_id,device_profile,lat,lon,connected,can_route
gateway,wisun_gateway,-25.43,-49.34,true,true
router,wisun_router,-25.43,-49.33,false,true
```

This excerpt assumes those two profiles are defined in the TOML. For a complete
table, see the [Wi-SUN example](https://github.com/ejamhour/network_planner_microservice/blob/main/examples/projects/graph_planner_wisun/nodes.csv).

## Coordinate construction feedback

Supply at least one complete coordinate pair. With only projected x/y, declare
scenario.working_crs. During compilation the service calculates the missing
pair. Embedded scenario sites follow the same resolution as CSV sites.

If both pairs are supplied, both are preserved. Separation above the configured
`[validation].coordinate_warning_tolerance_m` (default 1 metre) produces a
`coordinate_mismatch` warning in the build report and does not block compilation.
The report includes the site/pole ID, CRS, measured separation and original
values. Correct the source files and rebuild if the difference indicates an
input error. A position that cannot be constructed remains a blocking error.
