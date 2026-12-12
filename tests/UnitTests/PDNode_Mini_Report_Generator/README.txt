PDNode-Mini CSV Report Generator
================================
Requires Python 3.10+; no pip packages or internet required.

Usage (Windows or Linux):
  python generate_report.py PD_20V_10R_Test.json
  python generate_report.py PD_20V_10R_Test.json -o report.html

The JSON defines the report title, description, metadata and measurement list.
Add one entry per signal or CSV. Paths are relative to the JSON file.
Each measurement needs name, file, column; unit is optional.
Optional: time_column (numeric seconds or ISO datetime), window [start,end],
limits {"min": ..., "max": ...}, scale, delimiter, encoding, skip_rows.
Without time_column, the x axis is the zero-based data row index.
Windows are inclusive and relative to the first data row in each source.

Example current measurement entry (replace file/column names and windows with
actual values; this is a template, not measured data):
  {
    "name": "PD load current",
    "file": "current.csv",
    "column": "current_A",
    "time_column": "time_s",
    "unit": "A",
    "window": [10, 310],
    "idle": {"window": [0, 9]}
  }

For a separate idle capture, replace idle with:
    "idle": {"file": "idle.csv", "window": [0, 9]}
The idle object may override column, time_column, encoding, delimiter,
skip_rows and scale. The mean of valid idle samples is subtracted from all
current samples. No negative values are clipped. Statistics are arithmetic
sample statistics, not time-weighted averages. Missing evaluation samples
prevent PASS. Limits are optional; without limits, status is NOT EVALUATED.
Independent CSV time axes are not synchronized automatically; current and
voltage are not multiplied to derive power. A measured power column can be
added as another measurement.

The included example uses the observed active voltage interval (1-303s),
without acceptance limits. No current data were present in that CSV.
