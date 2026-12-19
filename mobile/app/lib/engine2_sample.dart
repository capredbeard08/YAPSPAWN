// Ready-to-render sample for the Engine 2 tab (River Niger). The publish block is
// read by the app and never sent to the renderer.
const engine2SampleSpec = r'''{
  "topic": "The River Niger: a river that turns away from the sea",
  "narration": "The River Niger begins in the highlands of Guinea, only about two hundred and forty kilometres from the Atlantic Ocean. Yet it turns away from the sea, and runs north-east, toward the edge of the Sahara. In Mali, it spreads into the Inner Niger Delta, a vast floodplain where nearly two thirds of its flow is lost to seepage and evaporation. Near Timbuktu it makes a great bend, and heads south-east through Niger. In Nigeria, at Lokoja, it meets its most important tributary, the Benue. From there it flows south, into a network of channels called the Niger Delta, and finally reaches the Gulf of Guinea. More than four thousand kilometres of river, to reach a sea that was close to its source all along.",
  "scene_plan": {
    "duration": 52,
    "size": [
      1080,
      1920
    ],
    "fps": 30,
    "scenes": [
      {
        "narration_excerpt": "The River Niger begins in the highlands of Guinea, only about two hundred and forty kilometres from the Atlantic Ocean.",
        "focus": {
          "lon": -10.7,
          "lat": 9.1,
          "span": 24
        },
        "country": "Guinea",
        "title": "Born in Guinea",
        "labels": [
          {
            "text": "Source",
            "lon": -10.7,
            "lat": 10.0
          },
          {
            "text": "Atlantic Ocean",
            "lon": -15.6,
            "lat": 8.2
          }
        ],
        "zones": [
          {
            "lon": -10.7,
            "lat": 9.1,
            "rx": 0.9,
            "ry": 0.7,
            "color": "#2f8dff"
          }
        ],
        "icons": [
          {
            "emoji": "🏔️",
            "lon": -10.7,
            "lat": 9.1
          }
        ]
      },
      {
        "narration_excerpt": "Yet it turns away from the sea, and runs north-east, toward the edge of the Sahara.",
        "focus": {
          "lon": -6.0,
          "lat": 12.0,
          "span": 42
        },
        "title": "Away from the sea",
        "arrows": [
          {
            "from": [
              -10.7,
              9.1
            ],
            "dest": [
              -4.4,
              14.5
            ],
            "bend": 0.15
          }
        ]
      },
      {
        "narration_excerpt": "In Mali, it spreads into the Inner Niger Delta, a vast floodplain where nearly two thirds of its flow is lost to seepage and evaporation.",
        "focus": {
          "lon": -4.4,
          "lat": 14.6,
          "span": 18
        },
        "country": "Mali",
        "country_color": "#ffb02e",
        "title": "The Inner Niger Delta",
        "labels": [
          {
            "text": "Inner Niger Delta",
            "lon": -4.4,
            "lat": 15.9
          }
        ],
        "zones": [
          {
            "lon": -4.5,
            "lat": 14.6,
            "rx": 1.6,
            "ry": 0.9,
            "color": "#2f8dff"
          }
        ],
        "icons": [
          {
            "emoji": "🌾",
            "lon": -4.5,
            "lat": 14.6
          }
        ],
        "source": "Source: FAO"
      },
      {
        "narration_excerpt": "Near Timbuktu it makes a great bend, and heads south-east through Niger.",
        "focus": {
          "lon": -0.5,
          "lat": 15.0,
          "span": 34
        },
        "country": "Niger",
        "country_color": "#ff765e",
        "title": "The Niger Bend",
        "labels": [
          {
            "text": "Timbuktu",
            "lon": -3.0,
            "lat": 17.3
          },
          {
            "text": "Niamey",
            "lon": 2.1,
            "lat": 12.9
          }
        ],
        "arrows": [
          {
            "from": [
              -3.0,
              16.8
            ],
            "dest": [
              2.1,
              13.5
            ],
            "bend": 0.12
          }
        ]
      },
      {
        "narration_excerpt": "In Nigeria, at Lokoja, it meets its most important tributary, the Benue.",
        "focus": {
          "lon": 7.0,
          "lat": 9.0,
          "span": 24
        },
        "country": "Nigeria",
        "title": "Where the Benue joins",
        "labels": [
          {
            "text": "Lokoja",
            "lon": 6.7,
            "lat": 7.1
          },
          {
            "text": "Benue",
            "lon": 10.6,
            "lat": 8.9
          }
        ],
        "arrows": [
          {
            "from": [
              2.1,
              13.5
            ],
            "dest": [
              6.7,
              7.8
            ],
            "bend": 0.12
          },
          {
            "from": [
              11.5,
              9.3
            ],
            "dest": [
              6.8,
              7.8
            ],
            "bend": -0.1,
            "color": "#ffb02e"
          }
        ]
      },
      {
        "narration_excerpt": "From there it flows south, into a network of channels called the Niger Delta, and finally reaches the Gulf of Guinea.",
        "focus": {
          "lon": 6.3,
          "lat": 5.0,
          "span": 13
        },
        "title": "The Niger Delta",
        "labels": [
          {
            "text": "Niger Delta",
            "lon": 6.2,
            "lat": 5.9
          },
          {
            "text": "Gulf of Guinea",
            "lon": 4.8,
            "lat": 3.4
          }
        ],
        "zones": [
          {
            "lon": 6.2,
            "lat": 4.9,
            "rx": 1.8,
            "ry": 0.9,
            "color": "#2f8dff"
          }
        ],
        "icons": [
          {
            "emoji": "🌊",
            "lon": 6.2,
            "lat": 4.6
          }
        ]
      },
      {
        "narration_excerpt": "More than four thousand kilometres of river, to reach a sea that was close to its source all along.",
        "focus": {
          "lon": -2.0,
          "lat": 11.0,
          "span": 60
        },
        "title": "Over 4,000 km",
        "arrows": [
          {
            "from": [
              -10.7,
              9.1
            ],
            "dest": [
              6.3,
              4.8
            ],
            "bend": 0.3
          }
        ],
        "source": "Sources: FAO, ESA, Wikipedia"
      }
    ]
  },
  "publish": {
    "title": "The River Niger: Born Near the Sea, It Turns Away",
    "description": "The River Niger begins in the highlands of Guinea, only about 240 kilometres from the Atlantic Ocean, yet it flows away from the sea through Mali, Niger and Nigeria before reaching the Gulf of Guinea.\n\nA short map documentary.\n\nSources: FAO, ESA, Wikipedia.\n\n#Shorts #RiverNiger #Geography #Africa #Maps",
    "tags": [
      "River Niger",
      "Niger River",
      "West Africa",
      "geography",
      "map documentary",
      "Nigeria",
      "Mali",
      "Guinea",
      "Niger Delta",
      "Shorts"
    ]
  }
}''';
