"""Permission manager: decides whether a tool call may run.

Rules
* Computer control (apps, mouse, keyboard, browser) requires the master switch.
* Reading or writing a path requires a folder permission; otherwise the user
  is asked (Approve once / Always allow / Deny).  "Approve once" lasts only
  for the current task.
* Overwriting, deleting, moving many files, submitting forms, sending,
  purchasing and closing windows always ask, every time.  Remembered
  approvals never authorise a new sensitive action.
* System folders can never be written.
* Full access (an explicit switch the user turns on in Permissions & Security)
  lets WorkMate read and save anywhere outside the system folders and open any
  app without asking each time.  It implies computer control.  Sensitive
  actions still ask every time, and shells / command lines stay blocked.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from .control import APPROVE_ALWAYS, DENY
from .folders import is_within, resolve_path
from .tools.base import PermissionDenied, Tool, ToolError

if TYPE_CHECKING:
    from workmate.storage.database import Database

    from .context import ToolContext

PROTECTED = [Path(os.environ.get("WINDIR", r"C:\Windows")),
             Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
             Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
             Path(os.environ.get("ProgramData", r"C:\ProgramData"))]


def _paths(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        out = []
        for v in value:
            out.extend(_paths(v))
        return out
    if isinstance(value, dict):
        return _paths(value.get("path"))
    return [str(value)]


class PermissionManager:
    def __init__(self, db: "Database"):
        self.db = db

    # -------------------------------------------------------------- queries
    @property
    def full_access(self) -> bool:
        return self.db.get_pref("sys.full_access", "0") == "1"

    @property
    def computer_control(self) -> bool:
        return self.full_access or self.db.get_pref("sys.computer_control", "0") == "1"

    @property
    def browser_allowed(self) -> bool:
        return self.db.get_pref("sys.browser", "1") == "1"

    def can_read(self, path: Path, ctx: "ToolContext | None" = None) -> bool:
        if self.full_access:
            return True
        if ctx is not None and any(is_within(path, f) for f in ctx.session_read):
            return True
        return any(fp.can_read and is_within(path, Path(fp.path)) for fp in self.db.folder_permissions())

    def can_write(self, path: Path, ctx: "ToolContext | None" = None) -> bool:
        if self.full_access and not any(is_within(path, d) for d in PROTECTED):
            return True
        if ctx is not None and any(is_within(path, f) for f in ctx.session_write):
            return True
        return any(fp.can_write and is_within(path, Path(fp.path)) for fp in self.db.folder_permissions())

    def app_allowed(self, app: str) -> bool:
        return self.full_access or self.db.app_permissions().get(app.lower(), False)

    def summary(self) -> str:
        perms = self.db.folder_permissions()
        lines = [f"Computer control: {'ON' if self.computer_control else 'OFF'}"]
        if self.full_access:
            lines.append("FULL ACCESS is ON: every folder outside the system folders may be read and written and "
                         "any app may be opened without asking (sensitive actions still ask).")
        if perms:
            lines += [f"Folder {fp.path}: {'read+write' if fp.can_write else 'read'}" for fp in perms]
        else:
            lines.append("No folders authorised yet (the user will be asked when needed).")
        apps = [a for a, ok in self.db.app_permissions().items() if ok]
        lines.append("Allowed applications: " + (", ".join(apps) if apps else "none yet (user is asked)"))
        return "\n".join(lines)

    # ----------------------------------------------------------- authorise
    def authorize(self, tool: Tool, args: dict, ctx: "ToolContext") -> None:
        if tool.needs_control and not self.computer_control:
            raise PermissionDenied("Computer control is turned off. You can allow it in Dashboard → "
                                   "Permissions & Security.")
        if tool.category == "browser" and not self.browser_allowed:
            raise PermissionDenied("Browser automation is disabled in Permissions & Security.")

        writes = [self._resolve(raw) for key in tool.writes for raw in _paths(args.get(key))]
        for p in writes:
            if any(is_within(p, d) for d in PROTECTED):
                raise PermissionDenied(f"WorkMate never writes inside system folders ({p}).")
        # writes first: a granted write permission also covers reading that folder, so a step that reads and
        # changes the same folder asks only once
        for p in writes:
            if not self.can_write(p, ctx):
                self._ask_folder(ctx, p, write=True)
        for key in tool.reads:
            for raw in _paths(args.get(key)):
                p = self._resolve(raw)
                if not self.can_read(p, ctx):
                    self._ask_folder(ctx, p, write=False)

        if tool.sensitive is not None:
            text = tool.sensitive(ctx, args)
            if text:
                decision = ctx.approvals.request("Approval needed", text, allow_always=False)
                ctx.audit(f"Approval for {tool.name}: {decision} — {text}")
                if decision == DENY:
                    raise PermissionDenied("You declined this action.")

    @staticmethod
    def _resolve(raw: str) -> Path:
        try:
            return resolve_path(raw)
        except ValueError as exc:
            raise ToolError(str(exc))

    def _ask_folder(self, ctx: "ToolContext", path: Path, write: bool) -> None:
        folder = path if path.is_dir() or not path.suffix else path.parent
        verb = "read and save files in" if write else "read files in"
        decision = ctx.approvals.request(
            "Folder access",
            f"WorkMate needs to {verb}:\n{folder}\n\n"
            f"“Approve” allows it for this task only. “Always allow” adds a permanent "
            f"{'read & write' if write else 'read'} permission you can remove in Permissions & Security.",
            allow_always=True)
        ctx.audit(f"Folder access {'write' if write else 'read'} {folder}: {decision}")
        if decision == DENY:
            raise PermissionDenied(f"Access to {folder} was declined.")
        if decision == APPROVE_ALWAYS:
            existing = {fp.path: fp for fp in self.db.folder_permissions()}.get(str(folder))
            self.db.set_folder_permission(str(folder), True, write or bool(existing and existing.can_write))
            ctx.audit(f"Folder permission granted by user: {folder} ({'read & write' if write else 'read'})",
                      category="security")
        else:
            (ctx.session_write if write else ctx.session_read).append(folder)
            if write:
                ctx.session_read.append(folder)

    def ask_app(self, ctx: "ToolContext", app: str) -> None:
        if self.app_allowed(app):
            return
        decision = ctx.approvals.request("Application access",
                                         f"WorkMate wants to open and operate “{app}”.", allow_always=True)
        ctx.audit(f"Application access {app}: {decision}")
        if decision == DENY:
            raise PermissionDenied(f"Opening {app} was declined.")
        if decision == APPROVE_ALWAYS:
            self.db.set_app_permission(app, True)
            ctx.audit(f"Application permission granted by user: {app}", category="security")
