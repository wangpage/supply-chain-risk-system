"""Prompts for alternative route suggestions."""

ROUTE_ALTERNATIVES_PROMPT = """Given the current risk assessment for the {origin} to {destination} route:

Risk Score: {risk_score}/100
Key Issues: {key_issues}

Available alternative routes and their characteristics:
{alternatives_data}

Evaluate each alternative and recommend the best option, considering:
1. Transit time impact
2. Cost implications (fuel, canal fees, port charges)
3. Risk reduction
4. Capacity availability
5. Seasonal factors

Respond in JSON format:
{{
    "recommended_route": {{
        "description": "<route description>",
        "via_ports": ["<port1>", "<port2>"],
        "transit_days": <int>,
        "cost_impact": "<percentage change>",
        "risk_reduction": "<percentage>",
        "rationale": "<why this is the best option>"
    }},
    "alternatives": [
        {{
            "description": "<route>",
            "transit_days": <int>,
            "risk_score": <0-100>,
            "pros": ["<pro1>"],
            "cons": ["<con1>"]
        }}
    ],
    "advisory": "<executive summary>"
}}"""

# Common alternative routes knowledge base
KNOWN_ALTERNATIVES = {
    "Asia-Europe via Suez": {
        "alternatives": [
            {
                "name": "Cape of Good Hope",
                "description": "Asia → Singapore → Durban → Cape Town → West Africa → Europe",
                "additional_days": 10,
                "additional_cost_pct": 15,
                "avoids": ["Red Sea", "Suez Canal", "Bab el-Mandeb"],
            },
            {
                "name": "Northern Sea Route (seasonal)",
                "description": "Asia → Bering Strait → Arctic → Northern Europe",
                "additional_days": -5,
                "additional_cost_pct": -10,
                "avoids": ["Suez Canal", "Malacca Strait"],
                "seasonal": "July-October only",
            },
        ]
    },
    "Asia-US East Coast": {
        "alternatives": [
            {
                "name": "All-Water via Suez",
                "description": "Asia → Suez → Mediterranean → Atlantic → US East Coast",
                "additional_days": 5,
                "additional_cost_pct": 10,
                "avoids": ["Panama Canal"],
            },
            {
                "name": "Intermodal via US West Coast",
                "description": "Asia → US West Coast → Rail/Truck → US East Coast",
                "additional_days": 3,
                "additional_cost_pct": 20,
                "avoids": ["Panama Canal", "Suez Canal"],
            },
        ]
    },
    "Transpacific": {
        "alternatives": [
            {
                "name": "Southern Route via Oceania",
                "description": "Asia → Australia → Pacific → US West Coast",
                "additional_days": 7,
                "additional_cost_pct": 12,
                "avoids": ["North Pacific storm zone"],
            },
        ]
    },
}
