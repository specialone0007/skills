# Changelog

User-visible changes by version, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [0.1.0] - 2026-12-13

### Added

- `tidy-commits`: regroups the commits a push would publish into a few logical ones. A bundled script does every git step: it keeps the content identical, checks each new commit with your build command, never touches the working folder or pushed commits, and leaves an undo command.
- A test suite for `tidy-commits`, run in CI on Linux, macOS and Windows.
- Repository layout: the `skills/` folder, the Claude Code plugin and marketplace files, install instructions for both routes, and CI validation of the plugin files.

[0.1.0]: https://github.com/specialone0007/skills/releases/tag/v0.1.0
