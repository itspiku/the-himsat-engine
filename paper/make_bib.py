"""Build refs.bib from DOI registries (Crossref, DataCite via doi.org), so that no entry is typed by hand.

Entries that have no registered DOI are in ``manual.bib``, each with the page they were read from.
"""

import html
import json
import re
import urllib.request
from pathlib import Path

DOIS = {
    "szabo2026": "10.3390/rs18234099", "carla2019": "10.1038/s41598-019-50792-y", "carla2017": "10.1007/s10346-016-0731-5",
    "kaab2021": "10.5194/tc-15-1751-2021", "manconi2015": "10.5194/nhess-15-1639-2015", "voight1988": "10.1038/332125a0",
    "shugar2021": "10.1126/science.abh4455", "vanwyk2022": "10.5194/nhess-22-3309-2022", "shin2023": "10.51387/23-NEJSDS51",
    "kang2026": "10.1038/s43247-026-03983-1", "meena2026nisar": "10.5194/egusphere-2026-5462", "zhu2026": "10.5194/egusphere-2026-6454",
    "lei2021autorift": "10.3390/rs13040749", "small2011": "10.1109/TGRS.2011.2120616", "torres2012": "10.1016/j.rse.2011.05.028",
    "strozzi2002": "10.1109/TGRS.2002.805079", "casu2011": "10.1109/TGRS.2010.2104325", "fukuzono1985": "10.3313/jls1964.22.2_8", "lazecky2020": "10.3390/rs12152430",
    "ramdas2026arl": "10.48550/arXiv.2612.19498", "dandapanthula2025": "10.48550/arXiv.2501.04130",
    "bhattacharyya2026": "10.48550/arXiv.2609.27179", "volkhonskiy2017": "10.48550/arXiv.1706.03415",
    "kahn2026": "10.48550/arXiv.2608.12422", "planetary2022": "10.5281/zenodo.7261897", "gilbert2018": "10.5194/tc-12-2883-2018",
    "kaab2023sedongpu": "10.5194/tc-17-2533-2023", "maghsoudi2022": "10.1016/j.rse.2022.113022", "icimod2026": "10.53055/ICIMOD.1150", "sah2026": "10.31223/x59n5n", "sah2026limits": "10.31223/X5KZ3G",
    "nichols2002": "10.1002/hbm.1058", "esfahani2026": "10.1029/2025GL121175",
    "wang2026": "10.1007/s10346-026-02842-6", "szczodrak2026": "10.3390/rs0004755568", "ming2026": "10.21203/rs.3.rs-11708481/v1",
    "manconi2024": "10.5194/nhess-24-3833-2024", "sah2026ends": "10.31223/x58j72", "sah2026optical": "10.22541/essoar.15011828/v2",
    "li2021stacking": "10.1109/JSTARS.2021.3072240", "raspini2018": "10.1038/s41598-018-25369-w",
    "jacquemart2021": "10.5194/nhess-21-629-2021", "dini2026": "10.5194/nhess-26-863-2026", "lei2022itslive": "10.5194/essd-14-5111-2022",
    "moretto2021": "10.3390/rs13183735", "manconi2021alias": "10.1016/j.enggeo.2021.106094", "gisinger2021": "10.1109/TGRS.2019.2961248",
    "lacroix2018": "10.1016/j.rse.2018.03.042",
}

PREPRINTS = ("10.5194/egusphere", "10.31223/", "10.21203/", "10.22541/")


def main() -> None:
    out, bad = [], []
    for key, doi in DOIS.items():
        try:
            req = urllib.request.Request(f"https://doi.org/{doi}", headers={"Accept": "application/x-bibtex; charset=utf-8"})
            bib = urllib.request.urlopen(req, timeout=40).read().decode("utf-8").strip()
            req = urllib.request.Request(f"https://doi.org/{doi}", headers={"Accept": "application/vnd.citationstyles.csl+json"})
            bib = html.unescape(bib).replace("&", "\\&")  # registries mix HTML entities into BibTeX
            bib = re.sub(r"month=(\w+)", lambda k: "month=" + k[1][:3].lower(), bib)
            bib = re.sub(r"(pages=\{[^}_]*)_\w+\}", r"\1}", bib)  # "8-13_1" in one registry entry
            bib = re.sub(r"(?i)\b(url|ISSN)=\{[^}]*\},?\s*", "", bib) if "doi=" in bib.lower() else bib
            bib = re.sub(r"\btitle=\{(.*?)\}(?=, \w+=)", r"title={{\1}}", bib, count=1)  # keep names in capitals
            bib = re.sub(r"title=\{\{.*?\}\}", lambda k: k[0].replace("_", r"\_"), bib, count=1)
            if doi.startswith(PREPRINTS) and "journal=" not in bib:
                bib = bib.replace("publisher={", "journal={Preprint, not peer reviewed}, publisher={", 1)
            m = json.loads(urllib.request.urlopen(req, timeout=40).read())
            out.append(re.sub(r"^\s*@(\w+)\{[^,]+,", rf"@\1{{{key},", bib, count=1))
            names = [a.get("family") or a.get("literal", "?") for a in m.get("author", [])]
            print(f"{key:18} {'; '.join(names[:3])}{' +' + str(len(names) - 3) if len(names) > 3 else ''} | {m.get('title')}")
        except Exception as e:
            bad.append((key, doi, str(e)[:80]))
    Path(__file__).with_name("refs.bib").write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print("NOT RESOLVED:", bad)


if __name__ == "__main__":
    main()
