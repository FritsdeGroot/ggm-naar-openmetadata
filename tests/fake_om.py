"""Nagebootste OpenMetadata (alleen woordenlijsttermen) voor tests van de loader.

Bootst het gedrag na dat op OpenMetadata 2.1.1 is vastgesteld (test-VM,
16/17-12-2026):
  - een termnaam is uniek binnen de glossary, hoofdletterongevoelig
    ("Geo-object" kan niet worden aangemaakt zolang "Geo-Object" bestaat);
  - een soft-verwijderde term houdt zijn naam bezet;
  - de FQN van een term volgt de naam van zijn parent;
  - entityStatus is eigendom van GlossaryTermApprovalWorkflow: zolang die
    actief is, geeft een directe wijziging 403;
  - moveAsync verplaatst asynchroon; DELETE met hardDelete/recursive.
Alleen de endpoints die de loader in deze tests gebruikt, zijn nagebootst.
Geen netwerk; alleen standaardbibliotheek.
"""
import copy
import json
import uuid
from urllib.parse import unquote


class Antwoord:
    def __init__(self, status_code, body):
        self.status_code = status_code
        self._body = body
        self.text = json.dumps(body, ensure_ascii=False)

    @property
    def ok(self):
        return 200 <= self.status_code < 300

    def json(self):
        return copy.deepcopy(self._body)

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}: {self.text}")


class FakeOM:
    """Sessie-achtig object: get/post/patch/delete met base_url, zoals requests.Session."""

    def __init__(self, glossary="GGM_Objecttypen", gebruiker="pipeline"):
        self.base_url = "http://fake-om"
        self.glossary = glossary
        self.gebruiker = gebruiker
        self.termen = {}          # id -> term
        self.aanroepen = []       # (methode, pad) voor controles in tests
        self.wachtende_moves = {} # id -> (parent_id, nog te wachten GET's): moveAsync is asynchroon
        self.move_vertraging = 1  # aantal GET's op de term voordat de verplaatsing zichtbaar is
        self.workflow = "actief"  # "actief", "opgeschort" of None (geen workflow)
        self.reviewers = []

    # ---------------------------------------------------------------- hulp
    def _fqn(self, term):
        if term.get("parent"):
            ouder = self.termen[term["parent"]["id"]]
            return f"{self._fqn(ouder)}.{term['name']}"
        return f"{self.glossary}.{term['name']}"

    def _herbereken_fqn(self):
        for t in self.termen.values():
            t["fullyQualifiedName"] = self._fqn(t)
            if t.get("parent"):
                ouder = self.termen[t["parent"]["id"]]
                t["parent"] = {"id": ouder["id"], "type": "glossaryTerm", "name": ouder["name"],
                               "fullyQualifiedName": ouder["fullyQualifiedName"]}

    def _naam_bezet(self, naam, behalve=None):
        return any(t["name"].casefold() == naam.casefold() and t["id"] != behalve
                   for t in self.termen.values())

    def _bestaat_al(self, naam):
        return Antwoord(400, {"code": 400, "message":
                              f"A term with the name '{naam}' already exists in '{self.glossary}' glossary."})

    def maak(self, naam, parent_naam=None, ea_id=None, description="", deleted=False, extension=None):
        """Testopbouw: zet een term direct in de catalogus."""
        parent = None
        if parent_naam:
            ouder = next(t for t in self.termen.values() if t["name"] == parent_naam)
            parent = {"id": ouder["id"], "type": "glossaryTerm", "name": ouder["name"]}
        ext = dict(extension or {})
        if ea_id:
            ext["ggmEaId"] = ea_id
        t = {"id": str(uuid.uuid4()), "name": naam, "displayName": naam, "description": description,
             "parent": parent, "extension": ext, "deleted": deleted, "references": [], "synonyms": [],
             "relatedTerms": [], "domains": [], "tags": [], "version": 0.1, "entityStatus": "Approved"}
        self.termen[t["id"]] = t
        self._herbereken_fqn()
        return t

    def op_naam(self, naam):
        return next((t for t in self.termen.values() if t["name"] == naam), None)

    # ---------------------------------------------------------------- HTTP
    def get(self, url, params=None):
        pad = unquote(url.replace(self.base_url, ""))
        params = params or {}
        self.aanroepen.append(("GET", pad))
        if pad == "/api/v1/users/loggedInUser":
            return Antwoord(200, {"name": self.gebruiker})
        if pad.startswith("/api/v1/governance/workflowDefinitions/name/"):
            if self.workflow is None:
                return Antwoord(404, {"message": "workflow not found"})
            return Antwoord(200, {"name": pad.split("/")[-1], "deployed": True,
                                  "suspended": self.workflow == "opgeschort"})
        if pad.startswith("/api/v1/glossaries/name/"):
            return Antwoord(200, {"id": f"glossary-{self.glossary}", "name": self.glossary,
                                  "fullyQualifiedName": self.glossary,
                                  "reviewers": [{"name": r} for r in self.reviewers]})
        if pad == "/api/v1/glossaryTerms":
            include = params.get("include", "non-deleted")
            data = [t for t in self.termen.values()
                    if include == "all" or (include == "deleted") == bool(t["deleted"])]
            return Antwoord(200, {"data": data, "paging": {"total": len(data)}})
        if pad.endswith("/versions"):
            tid = pad.split("/")[-2]
            t = self.termen.get(tid)
            if not t:
                return Antwoord(404, {"message": "not found"})
            return Antwoord(200, {"versions": [json.dumps({"version": t["version"], "updatedBy": self.gebruiker,
                                                           "description": t["description"]})]})
        if pad.startswith("/api/v1/glossaryTerms/") and pad.count("/") == 4:
            tid = pad.split("/")[-1]
            if tid in self.wachtende_moves:
                parent_id, n = self.wachtende_moves[tid]
                if n <= 0:
                    del self.wachtende_moves[tid]
                    self.termen[tid]["parent"] = {"id": parent_id}
                    self.termen[tid]["version"] = round(self.termen[tid]["version"] + 0.1, 1)
                    self._herbereken_fqn()
                else:
                    self.wachtende_moves[tid] = (parent_id, n - 1)
            t = self.termen.get(tid)
            return Antwoord(200, t) if t else Antwoord(404, {"message": f"glossaryTerm instance for {tid} not found"})
        if pad.startswith("/api/v1/glossaryTerms/name/"):
            fqn = pad[len("/api/v1/glossaryTerms/name/"):]
            t = next((t for t in self.termen.values() if t["fullyQualifiedName"] == fqn and not t["deleted"]), None)
            return Antwoord(200, t) if t else Antwoord(404, {"message": f"glossaryTerm instance for {fqn} not found"})
        return Antwoord(404, {"message": f"niet nagebootst: GET {pad}"})

    def post(self, url, json=None):
        pad = url.replace(self.base_url, "")
        self.aanroepen.append(("POST", pad))
        if pad != "/api/v1/glossaryTerms":
            return Antwoord(404, {"message": f"niet nagebootst: POST {pad}"})
        naam = json["name"]
        if self._naam_bezet(naam):
            return self._bestaat_al(naam)
        parent_naam = json["parent"].split(".")[-1] if json.get("parent") else None
        t = self.maak(naam, parent_naam=parent_naam, description=json.get("description", ""))
        return Antwoord(201, t)

    def put(self, url, data=None, headers=None):
        pad = url.replace(self.base_url, "")
        self.aanroepen.append(("PUT", pad))
        if pad.endswith("/moveAsync"):
            tid = pad.split("/")[-2]
            if tid not in self.termen:
                return Antwoord(404, {"message": "not found"})
            parent_id = json.loads(data)["parent"]["id"]
            if parent_id not in self.termen:
                return Antwoord(404, {"message": f"glossaryTerm instance for {parent_id} not found"})
            self.wachtende_moves[tid] = (parent_id, self.move_vertraging)
            return Antwoord(200, {"jobId": str(uuid.uuid4()), "entityName": self.termen[tid]["name"],
                                  "message": f"Move operation initiated for {self.termen[tid]['name']}"})
        return Antwoord(404, {"message": f"niet nagebootst: PUT {pad}"})

    def patch(self, url, data=None, headers=None):
        pad = url.replace(self.base_url, "")
        self.aanroepen.append(("PATCH", pad))
        tid = pad.split("/")[-1]
        t = self.termen.get(tid)
        if not t:
            return Antwoord(404, {"message": "not found"})
        ops = json.loads(data)
        if self.workflow == "actief" and any(o["path"] == "/entityStatus" for o in ops):
            return Antwoord(403, {"code": 403, "message": (
                f"The lifecycle stage of glossaryTerm '{t['fullyQualifiedName']}' is managed by the workflow "
                "'GlossaryTermApprovalWorkflow' and changes only through it. Use its approval tasks, or suspend "
                "the workflow to change the stage directly.")})
        nieuw = copy.deepcopy(t)
        for op in ops:
            delen = op["path"].strip("/").split("/")
            if op["op"] == "remove":
                if len(delen) == 2:
                    nieuw[delen[0]].pop(delen[1], None)
                continue
            if len(delen) == 1:
                nieuw[delen[0]] = op["value"]
            else:
                nieuw.setdefault(delen[0], {})[delen[1]] = op["value"]
        if nieuw["name"] != t["name"] and self._naam_bezet(nieuw["name"], behalve=tid):
            return self._bestaat_al(nieuw["name"])
        nieuw["version"] = round(t["version"] + 0.1, 1)
        self.termen[tid] = nieuw
        self._herbereken_fqn()
        return Antwoord(200, self.termen[tid])

    def delete(self, url, params=None):
        pad = url.replace(self.base_url, "")
        params = params or {}
        self.aanroepen.append(("DELETE", pad))
        tid = pad.split("/")[-1]
        if tid not in self.termen:
            return Antwoord(404, {"message": "not found"})
        kinderen = [k for k in self.termen.values() if (k.get("parent") or {}).get("id") == tid]
        if kinderen and params.get("recursive") != "true":
            return Antwoord(400, {"message": "Entity has children; use recursive=true"})
        for t_id in [k["id"] for k in kinderen] + [tid]:
            if params.get("hardDelete") == "true":
                del self.termen[t_id]
            else:
                self.termen[t_id]["deleted"] = True
        return Antwoord(200, {"id": tid})
