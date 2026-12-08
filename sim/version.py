"""The simulation's version and a short change log, shown on the stats page.

When the code changes, bump VERSION and add a line at the top of CHANGES.
"""

VERSION = "0.10"

# newest first: (version, date, what changed)
CHANGES = [
    ("0.10", "2026-12-08", "People remember what touched them and why; decisions record their reasons; "
                           "feuds, collections and shared grain; challengers run on real grievances. The paper "
                           "follows stories week to week and quotes people's own memories. New storylines page."),
    ("0.9.1", "2026-12-08", "Festivals: presidents refuse only when tight-fisted or short of money, and towns hold "
                            "their own feast if not. Runs replay exactly. Paper: fixed repeated lines, zero moves "
                            "and season-blind weather; added an automatic paper checker."),
    ("0.9", "2026-11-29", "Slack days: people stop making what is not selling and rest instead. Public works now take "
                          "real stone, timber and labor from people with slack days, and wear out and get mended."),
    ("0.8.1", "2026-11-29", "Paper: artists invite people to see a carving, painting or tapestry, and to hear a song or story."),
    ("0.8", "2026-11-28", "Prices: sellers hold back below cost, trades follow what buyers want, "
                          "better-off homes buy more. Fixed famines caused by trades that could not "
                          "get their materials."),
    ("0.7.1", "2026-11-28", "Paper and stats page: more context, fewer repeated stories."),
    ("0.7", "2026-11-27", "Life records, rest day, taverns and ale, festivals, contests and art."),
    ("0.5", "2026-11-27", "The daily paper and this stats page."),
    ("0.3", "2026-11-27", "Language and inventions."),
    ("0.2", "2026-11-27", "Government: elections, taxes, petitions and recalls."),
    ("0.1", "2026-11-27", "Core simulation: people, work, food, money and homes."),
]
