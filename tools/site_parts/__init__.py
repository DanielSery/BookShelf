"""Modules that write generated files for the published site, run by tools/build_site.py in name order.

Each has `build(out)`, which writes plain-named files under `out/data/`; build_site.py adds the
content hashes and the manifest afterwards. Import `chunk` from build_site for numbered files.
"""
