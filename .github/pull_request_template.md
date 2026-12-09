## Summary
<!-- Briefly describe what this PR adds or fixes. -->

## Type of Change
- [ ] New kernel source / device / toolchain / Kconfig preset
- [ ] New feature or workflow enhancement
- [ ] Bug fix or patch compatibility fix
- [ ] Documentation / CI improvement

## Verification Checklist
- [ ] `python3 scripts/validate.py` passes
- [ ] `python3 -m unittest discover -s tests -v` passes
- [ ] `shellcheck -x -S warning -e SC2154 scripts/*.sh` passes
- [ ] No workflow exceeds GitHub's 25 `workflow_dispatch` input limit
- [ ] No hardcoded personal tokens or unpinned third-party Actions
