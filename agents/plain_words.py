"""
Audit findings in words a business owner understands.

Each sentence says only what the check measured and what it can mean for them. The order of this table is the order of interest:
things the owner's customers notice come before server settings. A check that is not listed keeps the auditor's own wording.
Numbers are read from the finding itself, never estimated.
"""

import re
from typing import Any, Dict, Optional

_HARDENING = "Some standard browser protections are not switched on for your site."

# check_id -> (sentence, pattern that supplies the {0} in it)
PLAIN: Dict[str, tuple] = {
    "tls_certificate_invalid": ("Browsers cannot confirm your site's security certificate, so visitors can get a warning instead of your page.", None),
    "no_https": ("Your site loads without the padlock (HTTPS), so browsers mark it as not secure.", None),
    "noindex_set": ("Your homepage is currently telling Google not to show it in search results.", None),
    "robots_blocks_all": ("A setting on your site asks search engines to stay away from all of it.", None),
    "tls_certificate_expiring": ("Your security certificate runs out in {0} days. If it is not renewed, visitors will see a warning.", r"expires in (\d+) days"),
    "slow_lcp": ("The main part of your page took about {0} seconds to appear in a phone speed test.", r"is ([\d.]+)s"),
    "slow_ttfb": ("Your server took {0} seconds to start answering when I checked, so visitors wait before anything appears.", r"took (\d+) ms"),
    "low_lighthouse_score": ("Google's phone speed test scored your site {0} out of 100.", r"is (\d+)/100"),
    "missing_viewport_tag": ("Your site is not set up to fit phone screens.", None),
    "missing_meta_title": ("Your homepage has no page title, which is the headline people see in Google.", None),
    "missing_meta_description": ("Your homepage has no short description for Google to show under your name.", None),
    "form_fields_unlabeled": ("{0} boxes in your forms have no label, so some visitors cannot tell what to type in them.", r"^(\d+) form"),
    "images_missing_alt": ("{0} pictures have no text description, so screen readers and search engines cannot tell what they show.", r"^(\d+) image"),
    "zoom_disabled": ("Visitors on a phone cannot zoom in to read your page.", None),
    "directory_listing": ("Your homepage shows a plain list of the files on the server.", None),
    "mixed_content": ("Some parts of your secure pages still load over an unsecured connection.", None),
    "no_https_redirect": ("Typing your address without https opens the unsecured version of the site.", None),
    "layout_shift": ("Parts of your page jump around while it loads.", None),
    "slow_inp": ("Your page is slow to react when someone taps or clicks.", None),
    "missing_structured_data": ("Your site does not give search engines your business details in the format they read best.", None),
    "missing_entity_schema": ("Your site does not give search engines your business details in the format they read best.", None),
    "missing_sitemap": ("I could not find a sitemap, the page list that helps Google find all your pages.", None),
    "missing_spf": ("Your domain does not say which servers may send its email, which can send your emails to spam.", None),
    "missing_dmarc": ("Your domain has no rule against others sending email in your name.", None),
    "end_of_life_php": ("Your site runs on an old version of its programming language that no longer gets security fixes.", None),
    "missing_hsts": (_HARDENING, None),
    "missing_csp": (_HARDENING, None),
}
_ORDER = {check: place for place, check in enumerate(PLAIN)}


def interest(check_id: Optional[str]) -> int:
    """Lower means the owner is more likely to care. Used to break ties between findings of equal severity."""
    return _ORDER.get(check_id or "", len(_ORDER))


def sentence(finding: Dict[str, Any]) -> Optional[str]:
    """The plain sentence for a finding, or None when there is none to give."""
    entry = PLAIN.get(finding.get("check_id") or "")
    if not entry:
        return None
    text, pattern = entry
    if not pattern:
        return text
    match = re.search(pattern, finding.get("finding", ""))
    if not match:
        return None
    value = match.group(1)
    if finding["check_id"] == "slow_ttfb":
        value = f"{int(value) / 1000:.1f}"
    return text.format(value)
