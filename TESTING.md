# Local Test Bootstrap

Use the project virtual environment if it already exists:

```bash
cd /Users/paylakurusyan/Desktop/pythonProjects/veo3-flow
source .venv/bin/activate
```

If `.venv` does not exist yet, create it and install dependencies from [`requirements.txt`](/Users/paylakurusyan/Desktop/pythonProjects/veo3-flow/requirements.txt):

```bash
cd /Users/paylakurusyan/Desktop/pythonProjects/veo3-flow
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Set `PYTHONPATH` before running tests so local imports resolve the repo modules:

```bash
export PYTHONPATH=.
```

Quick smoke runs for the new production-studio flow:

```bash
.venv/bin/python tests/test_production_prompt.py
.venv/bin/python tests/test_bot_video_flow.py
```

Run the broader unittest suite:

```bash
.venv/bin/python -m unittest discover -s tests
```

If collection fails with `ModuleNotFoundError` for packages such as `aiogram`, `google.genai`, or `jwt`, it means the environment is missing installed dependencies rather than the repo imports being broken. Reinstall from [`requirements.txt`](/Users/paylakurusyan/Desktop/pythonProjects/veo3-flow/requirements.txt) and rerun with `PYTHONPATH=.`.
