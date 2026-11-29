FerideYoldasSV =
{
    ["surum"] = 1,
    ["sonKarakter"] = "8798292000000001",
    ["yapistirilan"] = "Feride: kuzeydeki mezarl\196\177\196\159a git.",
    ["ayarlar"] =
    {
        ["kopru"] = true,
        ["hucre"] = 4,
        ["bekleme"] = 250,
        ["mod"] = 2,
        ["harf"] = "tam",
        ["panelX"] = 812.5000000000,
        ["panelY"] = 140,
        ["panelAcik"] = false,
    },
    ["karakterler"] =
    {
        ["8798292000000001"] =
        {
            ["ad"] = "Aelin Sarethi",
            ["zaman"] = 1795800123,
            ["eklenti"] = "1.0.0",
            ["odak"] = 1,
            ["oyuncu"] =
            {
                ["t"] = "player",
                ["name"] = "Aelin Sarethi",
                ["level"] = 14,
                ["cp"] = 0,
                ["class"] = "Templar",
                ["race"] = "Breton",
                ["alliance"] = "Daggerfall Covenant",
            },
            ["bolge"] =
            {
                ["t"] = "zone",
                ["zone"] = "Glenumbra",
                ["sub"] = "Daggerfall",
                ["map"] = "Glenumbra",
                ["id"] = 3,
            },
            ["gorevler"] =
            {
                [1] =
                {
                    ["t"] = "quest",
                    ["i"] = 1,
                    ["name"] = "The Lion's Den",
                    ["bg"] = "King Emeric asked me to look into rumors of a \"traitor\" inside Castle Daggerfall.",
                    ["step"] = "I should speak with Captain Rolston at the castle gate.",
                    ["track"] = "",
                    ["done"] = false,
                    ["focus"] = true,
                    ["level"] = 14,
                    ["qtype"] = 2,
                    ["rep"] = 0,
                    ["zone"] = "Glenumbra",
                    ["steps"] =
                    {
                        [1] =
                        {
                            ["text"] = "I should speak with Captain Rolston at the castle gate.",
                            ["over"] = "",
                            ["vis"] = 0,
                            ["c"] =
                            {
                                [1] =
                                {
                                    ["t"] = "Talk to Captain Rolston",
                                    ["n"] = 0,
                                    ["m"] = 1,
                                    ["ok"] = false,
                                    ["f"] = false,
                                },
                            },
                        },
                        [2] =
                        {
                            ["text"] = "",
                            ["over"] = "Optional",
                            ["vis"] = 1,
                            ["c"] =
                            {
                                [1] =
                                {
                                    ["t"] = "Search the guard barracks for clues",
                                    ["n"] = 1,
                                    ["m"] = 3,
                                    ["ok"] = false,
                                    ["f"] = false,
                                },
                            },
                        },
                    },
                },
                [2] =
                {
                    ["t"] = "quest",
                    ["i"] = 3,
                    ["name"] = "Wolves at the Door",
                    ["bg"] = "Farmers near Lion Guard Redoubt complain about wolves.",
                    ["step"] = "Thin the wolf pack near the farms.",
                    ["done"] = false,
                    ["focus"] = false,
                    ["zone"] = "Glenumbra",
                    ["steps"] =
                    {
                        [1] =
                        {
                            ["text"] = "Thin the wolf pack near the farms.",
                            ["vis"] = 0,
                            ["c"] =
                            {
                                [1] =
                                {
                                    ["t"] = "Kill Wolves",
                                    ["n"] = 2,
                                    ["m"] = 6,
                                    ["ok"] = false,
                                    ["f"] = false,
                                },
                            },
                        },
                    },
                },
            },
            ["konusmalar"] =
            {
                [1] =
                {
                    ["t"] = "dialog",
                    ["kind"] = "greeting",
                    ["npc"] = "Captain Rolston",
                    ["cap"] = "Daggerfall Guard",
                    ["text"] = "You're the one the King sent? Keep your voice down.\nSomeone in these walls is selling our patrol routes.",
                    ["zaman"] = 1795800050,
                    ["n"] = 1,
                    ["opts"] =
                    {
                        [1] =
                        {
                            ["t"] = "Who do you suspect?",
                            ["ty"] = 0,
                            ["imp"] = true,
                            ["ch"] = false,
                        },
                        [2] =
                        {
                            ["t"] = "|cFFFFFF[Persuade]|r Tell me everything, Captain.",
                            ["ty"] = 0,
                            ["imp"] = false,
                            ["ch"] = false,
                        },
                    },
                },
            },
            ["kitaplar"] =
            {
                [1] =
                {
                    ["t"] = "book",
                    ["title"] = "A Short History of Daggerfall",
                    ["body"] = "Daggerfall was founded long before the Covenant.\n\"The sea gives, and the sea takes.\"",
                    ["id"] = 77,
                    ["zaman"] = 1795800070,
                },
            },
            ["npc"] =
            {
            },
            ["olaylar"] =
            {
                [1] =
                {
                    ["t"] = "event",
                    ["e"] = "quest_added",
                    ["i"] = 1,
                    ["name"] = "The Lion's Den",
                    ["zaman"] = 1795800010,
                },
            },
            ["sorular"] =
            {
                [1] =
                {
                    ["t"] = "ask",
                    ["text"] = "Kaptan bana g\195\188veniyor mu?",
                    ["n"] = 1,
                    ["zaman"] = 1795800090,
                },
            },
        },
    },
}
