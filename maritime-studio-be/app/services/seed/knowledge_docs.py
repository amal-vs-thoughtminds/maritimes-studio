"""Reference documents loaded into the starter knowledge bases (original summaries, not quotations)."""

KNOWLEDGE_BASES = [
    {
        "name": "Maritime conventions and compliance",
        "description": "IMO conventions, port state control and emissions rules in plain language.",
        "docs": [
            ("IMO conventions at a glance", """SOLAS (Safety of Life at Sea) sets minimum standards for ship construction, fire protection, life-saving appliances, radio communication and safe navigation. Chapter IX makes the ISM Code mandatory, and chapter XI-2 introduces the ISPS Code for ship and port facility security.

MARPOL (Prevention of Pollution from Ships) has six annexes: I oil, II noxious liquid substances in bulk, III harmful substances in packaged form, IV sewage, V garbage, and VI air pollution and energy efficiency. Annex VI contains the sulphur limit of 0.50% m/m outside emission control areas and 0.10% inside them, and the energy efficiency framework (EEDI, EEXI, SEEMP and the CII rating).

STCW sets training, certification and watchkeeping standards for seafarers. The Maritime Labour Convention (MLC 2006) covers seafarers' working and living conditions, including hours of rest, repatriation and wages.

The Load Line Convention fixes the minimum freeboard of a ship. The Ballast Water Management Convention requires approved treatment systems and a ballast water management plan. The International Convention on Civil Liability for Bunker Oil Pollution Damage requires ships above 1,000 GT to carry insurance and a certificate."""),
            ("Carbon Intensity Indicator (CII) and EEXI", """The Carbon Intensity Indicator rates operational efficiency from A (best) to E (worst) every calendar year for cargo, tanker and passenger ships of 5,000 GT and above. The attained CII is the grams of CO2 emitted per unit of transport work, using fuel consumed, a fuel-specific CO2 factor, capacity (deadweight for most cargo ships) and distance sailed.

The required CII is a reference line for the ship type and size, reduced each year by a reduction factor (5% in 2023, 7% in 2024, 9% in 2025 and 11% in 2026). Rating boundaries are set relative to the required value: A below 0.86, B up to 0.94, C up to 1.06, D up to 1.18, and E above that.

A ship rated D for three consecutive years, or E in any year, must submit a corrective action plan in its SEEMP. Typical levers are slower sailing, just-in-time arrival, hull and propeller cleaning, weather routing, trim optimisation and, for a longer term, alternative fuels.

The Energy Efficiency Existing Ship Index (EEXI) is a one-off technical check against a required value, usually met by engine power limitation. Common CO2 conversion factors are about 3.114 t CO2 per tonne for heavy fuel oil, 3.151 for VLSFO and low-sulphur fuel oil, 3.206 for marine gas oil, 2.750 for LNG and 1.375 for methanol."""),
            ("Port state control inspections", """Port state control (PSC) lets a port State inspect foreign ships for compliance with international conventions. Regimes are organised regionally: Paris MoU, Tokyo MoU, Indian Ocean MoU, Black Sea MoU, Mediterranean MoU, Abu Dhabi MoU, Riyadh MoU, Viña del Mar Agreement and the US Coast Guard programme.

Ships are selected by a risk profile built from ship type and age, flag performance, recognised organisation performance, company performance, and the ship's own inspection history. Higher-risk ships are inspected more often and with a more detailed scope.

A deficiency is a failure to meet a convention requirement. The inspector may require rectification before departure, within 14 days, or at the next port. A detention is imposed when deficiencies are clearly hazardous to safety, health or the environment; the ship may not sail until they are fixed. Repeated detentions can lead to a banning order.

Documents an inspector expects to see include the statutory certificates, the safety management certificate, crew certificates and endorsements, the record of hours of rest, oil record book, garbage record book, and the ballast water record. A short, tidy document pack and a prepared bridge and engine room shorten inspections."""),
            ("Sanctions screening and AIS integrity", """Maritime sanctions compliance looks at the vessel, its owners and managers, the cargo, the counterparties and the trading pattern. Red flags include vessels that switch off AIS transmission for long periods, loiter or transfer cargo at sea outside normal ports, frequently change name, flag or manager, use a flag that was recently registered or is not recognised, or sail to a port that is inconsistent with the declared cargo.

Screening a vessel by IMO number rather than by name avoids confusion between similar names. Compare the IMO number against ownership records, check the ownership chain to the ultimate beneficial owner, and review the last port calls for gaps.

A screening tool gives an indication only. Decisions on whether to accept a call, a cargo or a charterer belong to a trained compliance officer, using official sanctions lists and company policy. Never help disguise a vessel's identity, location or the origin of a cargo."""),
        ],
    },
    {
        "name": "Port and commercial handbook",
        "description": "Laytime and demurrage, berth planning, bunkering and port call procedures.",
        "docs": [
            ("Laytime, demurrage and despatch", """Laytime is the time the charterer is allowed to load or discharge without paying extra. It starts when a valid notice of readiness (NOR) has been tendered and accepted, plus any notice time written into the charter party, and stops when operations are completed (hoses disconnected, or documents on board, as the contract says).

Under SHINC terms Sundays and holidays count as laytime; under SHEX terms they are excluded unless used. Time lost to bad weather, strikes, or the ship's own breakdowns may be excepted depending on the clauses. Shifting time between berths is usually counted.

When laytime expires the vessel goes on demurrage, a daily rate paid by the charterer for the delay. The principle is 'once on demurrage, always on demurrage': exceptions generally stop applying once laytime has run out, unless the charter says otherwise. Despatch is the reward for finishing early, commonly half the demurrage rate and paid on the time saved.

To calculate, add the time used from commencement of laytime to completion, subtract excepted periods, compare with the laytime allowed, and multiply the difference in days by the demurrage or despatch rate. Always check the governing clauses; wording such as WIBON, WIPON and 'reachable on arrival' changes when time starts."""),
            ("Berth planning and just-in-time arrival", """A berth plan assigns each arriving vessel a berth and a time window. The inputs are the vessel's length, beam and draught, the cargo type and handling equipment, the berth's length and depth, tide, tugs and pilots, and the previous and next calls at the berth. A turnaround buffer of about an hour or more between vessels allows mooring and unmooring.

Waiting at anchor burns fuel and emits CO2 for no commercial benefit. Just-in-time (JIT) arrival gives the master a target time over berth and lets the ship slow down on passage so that it arrives when the berth is ready. Because fuel use grows roughly with the cube of speed, a modest speed reduction over a long distance can save a large share of fuel.

Practical rules: confirm the berth window with the terminal before changing speed, respect the charter party's speed and consumption warranties, keep safety of navigation and weather in view, and agree changes with the charterer. If the window moves, update the ETA and notify the agent, pilots and tugs.

Pilotage and towage depend on weather limits. A port typically sets wind and wave limits for pilot boarding and for berthing; when conditions exceed them, moves are postponed, which shifts every later booking."""),
            ("Port call checklist", """Before arrival: send a pre-arrival notification with ETA, draft, cargo and crew details; confirm berth, pilot and tug bookings with the agent; check the port's restrictions on draft, length and working hours; prepare the document pack (certificates, crew list, ship's particulars, waste notification, ISPS declaration if needed) and confirm customs and immigration clearance.

On arrival: report to VTS on the working channel at the stated distance, take the pilot, follow the agreed berthing plan, and tender the notice of readiness at the proper time under the charter. After berthing: hold the pre-cargo meeting, agree the cargo plan, check draught surveys and keep the statement of facts up to date.

Before departure: complete cargo documents, release the final draught, confirm bunkers and stores, make sure all lines and gangway are secured for sailing, and pass the departure report. Record any incident, near miss or damage straight away; an early, factual report protects the ship's position later."""),
            ("Bunkering basics", """Marine fuels are sold by grade and sulphur content: VLSFO (up to 0.50% sulphur), MGO and MDO distillates (up to 0.10% sulphur, needed in emission control areas without a scrubber), and high-sulphur fuel oil for ships with an approved exhaust gas cleaning system. LNG, methanol and biofuel blends are growing options.

A bunker delivery note records the quantity, grade, density and sulphur content, and must be kept on board for three years together with a representative sample sealed at delivery. Quantity is checked by tank soundings or a mass flow meter. Disputes are decided on the MARPOL sample, so witness the sampling.

Major bunkering hubs include Singapore, Fujairah, Rotterdam, Antwerp, Houston, Port Said, Piraeus and Tanger Med. Prices differ by port because of supply, taxes and barge availability; compare the delivered price with the deviation cost when planning where to bunker."""),
        ],
    },
]
