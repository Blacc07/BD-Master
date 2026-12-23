# Evidence source independence

The autonomous decision engine includes source diversity in its evidence-confidence
heuristic. Counting raw hostnames can overstate independence when several pages
come from subdomains of the same organisation (for example, `www.example.com`
and `research.example.com`).

The engine now groups common subdomains under one conservative source group.
It also collapses known shared-hosting suffixes (such as GitHub Pages and
Vercel-hosted subdomains) into one group, because separate tenant hostnames on
the same hosting platform are not automatically independent publishers.

For common compound public suffixes (for example, `co.uk` and `com.au`), the
group includes the registrable name plus the compound suffix. This is a small,
maintained heuristic, **not a complete Public Suffix List**. Unrecognised suffix
patterns may be grouped conservatively by their final two labels. This can
understate independence, but is designed not to award extra confidence merely
because one organisation publishes across several subdomains.

The confidence score remains an internal heuristic, not a calibrated probability.
Source independence is only one component; it does not establish factual
independence, editorial independence, or ownership of a source.
