# Contributing

Thank you for helping people find their families.

## The most valuable contributions

1. **Archive guides** (`docs/archives/<region>.md`): which record sets exist for a country or region, which years, where they are online, whether they are indexed, login or CAPTCHA requirements, and pitfalls. Agents read these to estimate leads.
2. **Dashboard translations** (`kintrace/templates/i18n/<code>.json`): copy `uk.json`, translate the values while preserving `{placeholder}` tokens, and run the test suite (it checks that every dashboard and progress-page phrase is covered).
3. **Better agent instructions** in `kintrace/project_template/.claude/agents/`, especially lessons from real runs. Keep `examples/demo-family/` in sync when updating `project_template/`.
4. **Report features**: fan/hourglass charts, map view, GEDCOM import.

## Development

```bash
git clone https://github.com/kdiachenko-labs/kintrace.git && cd kintrace
python3 -m unittest discover -s tests -v
cd examples/demo-family && PYTHONPATH=../.. python3 -m kintrace build --open
```

Verify packaging and CLI smoke flow after template or `pyproject.toml` changes:

```bash
pip install --no-deps .
kintrace init /tmp/kin-smoke && (cd /tmp/kin-smoke && kintrace build && kintrace gedcom)
```

No runtime dependencies — please keep it that way.

## Ground rules

- **Never commit real family data**, especially about living people or real personal archive references. Use synthetic examples only.
- **Agents must never be told to bypass CAPTCHAs, logins, paywalls, or terms of use.** Those belong in `needs-you.md`.
