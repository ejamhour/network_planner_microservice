# E06 mesh replanning

Open the [E06 notebook](../../notebooks/v2_e06_mesh_replanning.ipynb) to inspect
the supplied mesh network and try a different connection for one radio.

The starting network has 58 interfaces and 57 links. All required interfaces
are connected. Five links exceed the quality target of 3.25, and all are
within the hard limit of 6.54. The project includes 8,426 cached feature records
and 39 attached devices.

The notebook opens the saved solution and starts a search when you click
**Propose**. **Apply** saves the selected connection. **Discard** keeps the
current connection.
