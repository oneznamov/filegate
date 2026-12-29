# Contributing

Bug reports and pull requests are welcome.

```bash
git clone https://github.com/oneznamov/filegate
cd filegate
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
ruff check .
python -m pytest
```


A bug report is most useful with the command, the output and the smallest input that shows the problem. Remove real names, passwords and business data first.

A pull request should include a test that fails without the change.
