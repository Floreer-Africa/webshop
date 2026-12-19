"""webshop ships the workspace behind the desk route it advertises (PR-Foundry/client_app#21).

`add_to_apps_screen` sends the Apps-screen tile to `/desk/webshop`. The desk opens that
route only when a Workspace with the slug `webshop` exists; with none it bounces to a
blank page and logs nothing (framework#139). client_app used to create the Workspace at
runtime; client_app#19 retired that helper, so a fresh site got the tile and no page.

These tests read the workspace through the same walk `frappe.model.sync.sync_for` uses
on install and migrate, so they pass only when a fresh site would receive the record.
"""

import os

import frappe
from frappe.model.sync import get_doc_files
from frappe.modules.import_file import import_doc, read_doc_from_file
from frappe.tests import IntegrationTestCase

from webshop import hooks

DESK_PREFIX = "/desk/"
PROBE_NAME = "Webshop Import Probe client_app-21"


def _slug(name: str) -> str:
	"""The `/desk/<slug>` a Workspace name answers to (frappe's router lowercases and hyphenates)."""
	return name.lower().replace(" ", "-")


def _shipped_workspaces() -> list[dict]:
	"""Workspaces webshop ships, found exactly as `sync_for("webshop")` finds them."""
	files = []
	for module in frappe.local.app_modules.get("webshop") or []:
		folder = os.path.dirname(frappe.get_module(f"webshop.{module}").__file__)
		files = get_doc_files(files=files, start_path=folder)

	workspaces = []
	for path in files:
		docs = read_doc_from_file(path)
		for doc in docs if isinstance(docs, list) else [docs]:
			if doc.get("doctype") == "Workspace":
				workspaces.append(doc)
	return workspaces


def _webshop_modules() -> set[str]:
	return set(frappe.get_module_list("webshop"))


class TestShippedDeskWorkspace(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self._developer_mode = frappe.conf.get("developer_mode")

	def tearDown(self):
		# Developer mode would export the probe into the app's files and remove the folder
		# on delete; keep it off until the probe is gone.
		frappe.conf.developer_mode = 0
		if frappe.db.exists("Workspace", PROBE_NAME):
			frappe.delete_doc("Workspace", PROBE_NAME, force=True, ignore_permissions=True)
		# Commit the removal so no probe survives into a later test, whatever committed in between.
		frappe.db.commit()
		frappe.conf.developer_mode = self._developer_mode
		super().tearDown()

	def test_every_advertised_desk_route_has_a_shipped_workspace(self):
		shipped = {
			_slug(ws["name"])
			for ws in _shipped_workspaces()
			if ws.get("public") and ws.get("module") in _webshop_modules()
		}
		missing = [
			entry["route"]
			for entry in hooks.add_to_apps_screen
			if entry["route"].startswith(DESK_PREFIX) and entry["route"][len(DESK_PREFIX) :] not in shipped
		]
		self.assertEqual(missing, [], "advertised desk route with no workspace shipped by webshop")

	def test_shipped_workspace_links_open_a_list(self):
		"""A link to a child table or a missing DocType renders a card row that opens nothing."""
		workspaces = _shipped_workspaces()
		self.assertTrue(workspaces, "webshop ships no workspace")

		dead = []
		for ws in workspaces:
			targets = [row["link_to"] for row in ws.get("links", []) if row.get("type") == "Link"]
			targets += [row["link_to"] for row in ws.get("shortcuts", []) if row.get("type") == "DocType"]
			for target in targets:
				if not frappe.db.exists("DocType", target):
					dead.append(f"{ws['name']}: {target} is not a DocType")
				elif frappe.get_meta(target).istable:
					dead.append(f"{ws['name']}: {target} is a child table")
		self.assertEqual(dead, [])

	def test_install_import_creates_a_public_workspace(self):
		"""Import the shipped record the way `sync_for` does, under a probe name.

		The probe name keeps the site's own `Webshop` workspace untouched; everything else
		is the shipped document as install and migrate would insert it.
		"""
		shipped = next(ws for ws in _shipped_workspaces() if _slug(ws["name"]) == "webshop")
		frappe.conf.developer_mode = 0
		probe = dict(shipped, name=PROBE_NAME, label=PROBE_NAME, title=PROBE_NAME)

		import_doc(docdict=probe, ignore_version=True)

		row = frappe.db.get_value(
			"Workspace", PROBE_NAME, ["public", "module", "standard", "is_hidden"], as_dict=True
		)
		self.assertEqual((row.public, row.module, row.standard, row.is_hidden), (1, "Webshop", 1, 0))
		self.assertEqual(
			frappe.db.count("Workspace Link", {"parent": PROBE_NAME, "type": "Link"}),
			len([r for r in shipped["links"] if r["type"] == "Link"]),
		)
