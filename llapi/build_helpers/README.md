# Build evidence helpers

`latest_upstream.py` requires the official upstream branch to match the
reviewed commit in `../UPSTREAM.json`. Network failures and changed commits
stop compilation; they do not silently substitute sources.

`evidence.py` checks original Quartus synthesis, timing and constraint reports.
The build wrapper retains failed reports and any newly generated experimental
RBF without claiming stable or hardware acceptance.

Run the rejection tests with:

```sh
python3 -m unittest discover -s llapi/build_helpers -p 'test_*.py' -v
```
