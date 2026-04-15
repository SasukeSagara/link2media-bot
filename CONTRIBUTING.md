# Contributing

Thanks for contributing to this project.

## Getting started

1. Fork the repository and create a branch.
2. Run the project locally.
3. Run tests before opening a PR:

```bash
uv run pytest
```

## What matters

- Follow the layered architecture (`presentation` / `application` / `domain` / `infrastructure`).
- Do not mix transport and business logic.
- Add tests when behavior changes.
- Update documentation when configs or flows change.

## PR description

- What changed and why.
- How it was tested.
- Remaining risks and limitations.
