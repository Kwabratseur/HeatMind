# HeatMind Lab: try it before you do it

HeatMind Lab is an app for Linux, Windows and macOS. It simulates a house on your own computer and
runs the same engine that controls yours in Home Assistant. Use it to see what a bigger battery, better
insulation or another contract would do, before you buy anything. It needs no Home Assistant, but it can
start from your own house when you have one.

It changes nothing in Home Assistant, unless you [switch that on yourself](#control-your-real-house-from-the-app).

## Install

Take the file for your computer from the [latest release of moprecont](https://github.com/Kwabratseur/moprecont/releases/latest):

| Computer | File |
|---|---|
| Fedora | `HeatMind-Lab-…-linux-x86_64.rpm` |
| Debian, Ubuntu | `…deb` |
| other Linux | `…AppImage`: make it executable and start it |
| Windows | the installer (`…exe`) |
| Mac with Apple silicon | `…dmg` |

```bash
sudo dnf install ./HeatMind-Lab-*-linux-x86_64.rpm
```

The packages have no paid certificate. Windows and macOS therefore ask for confirmation the first
time; on a Mac that is under System Settings, Privacy & Security, *Open anyway*.

## The first five minutes

1. Start the app. A simulated house is running straight away and HeatMind controls it.
2. The app offers a **tour** along every tab. You find it again behind the button **Guide**. There you also find
   **Explain every field**: point at any field, button or chart, on any tab, and read what it is and what a good value is.
   Type a word to find a setting; a result opens its tab.
3. Open **Guide** once more and click one of the examples below. It fills in the page *What if* and starts it.
4. Read the answer, change one number and click **Calculate** for your own question.

![The guide with its examples](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/lab-guide.jpg)

| Tab | For |
|---|---|
| **Diorama**, **Control** | the pages you know from Home Assistant, on the simulated house; the [question mark](Diorama.md#start-with-the-tour) has a tour of each, and [explains every field](Diorama.md#explain-every-field) |
| **Twin** | the same house twice: with HeatMind and with an ordinary thermostat. The bar at the bottom has the prices and the month it begins in |
| **What if** | your house with something changed, next to your house as it is |
| **House** | choose a standard house, build your own, or copy your real one; add a hot water tank, a fan, cooling or blinds |
| **Research** | official BOPTEST buildings and replays, with every control of HeatMind and its own pages for any moment of a run |
| **Library** | every test you did: find, compare, run again, share |
| **Settings** | Home Assistant, access for AI assistants, language and speed |

The label at the top always says what you are looking at: green is your real house, orange a simulation,
blue a stored test. Pink is your real house with its controls switched on.

## The examples, worked out

These are real outcomes of the example house (terraced, 5 rooms, heat pump of 8 kW, 4.3 kWp of panels, battery of
10 kWh), three winter days each. Yours will differ: that is the point of the app. Two or three minutes per example.

### How to read a result

- **As it is** is always the first row. Everything else is compared with it, with the same weather and the same people.
- **Difference per day** is the money. What is still in the battery and the car at the end is counted, so a full
  battery is not a loss.
- **Too cold** adds up how far and how long rooms were below your wish: 4 °C·h is one degree too cold for four hours,
  all rooms together. Cheaper only counts when this number stays about the same.
- **Three winter days are not a year.** Panels do little in winter and a battery works differently in summer. Ask the
  same question for another season before you decide.

### Is a bigger battery worth it?

| | Costs, 3 days | Per day | Too cold |
|---|---|---|---|
| As it is, 10 kWh | €39.01 | | 3.6 °C·h |
| 20 kWh | €36.95 | −€0.69 | 3.9 °C·h |
| No battery | €43.20 | +€1.39 | 4.6 °C·h |

The first 10 kWh save twice as much as the next 10. That is normal: the first part of a battery is used every day, the
rest only when prices differ a lot. If every day were like these, the extra 10 kWh would save some €250 a year; put
that next to the price of the battery.

### Which energy contract fits my house?

| | Costs, 3 days | Per day | Too cold |
|---|---|---|---|
| As it is: market prices, on average €0.30 | €39.01 | | 3.6 °C·h |
| Day and night: €0.28 and €0.24 | €28.82 | −€3.40 | 0.4 °C·h |
| One price: €0.28 | €32.48 | −€2.18 | 0.6 °C·h |

These days are expensive ones on the market, with peaks of €0.61. A fixed price then wins, and the house is even warmer,
because there are no peaks to avoid. In a cheap, windy week it can be the other way round. Fill in the prices of the
offer you have, and try more than one season. With your own house the example also shows a dynamic contract.

### Solar panels or insulation first?

![Solar panels and insulation in one table](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/lab-panels-insulation.jpg)

| | Costs, 3 days | Per day | Too cold |
|---|---|---|---|
| As it is | €39.01 | | 3.6 °C·h |
| 4 kWp more panels | €35.19 | −€1.28 | 4.8 °C·h |
| Very good insulation | €32.82 | −€2.07 | 1.9 °C·h |
| Both | €29.60 | −€3.14 | 0.3 °C·h |

In winter insulation wins, and it is the only one that also makes the house warmer. The heat pump uses 39.5 kWh instead
of 56.2. Ask the same for spring and the panels catch up. Two values next to each other in two fields give this table.

### What does one degree cooler save?

| | Costs, 3 days | Per day | Heat pump |
|---|---|---|---|
| As it is | €39.01 | | 56.2 kWh |
| Every room 1 °C lower | €37.38 | −€0.55 | 51.8 kWh |
| Every room 1 °C higher | €40.71 | +€0.57 | 60.7 kWh |

About 8% less electricity for the heat pump per degree. *Too cold* is counted from the new wish here, so it does not
tell that you feel a degree less.

### Comfort, balance or economical?

| | Costs, 3 days | Per day | Too cold |
|---|---|---|---|
| As it is, balance | €39.01 | | 3.6 °C·h |
| Comfort | €40.47 | +€0.49 | 0.6 °C·h |
| Cheap | €38.61 | −€0.14 | 25.0 °C·h |
| Economical | €38.26 | −€0.25 | 38.1 °C·h |

This is why the last column is there. *Economical* saves 25 cents a day here and gets ten times as far below your
wishes. For this house *Balance* is the better deal, and *Comfort* costs less than half a euro a day.

### Is the new controller better than the previous one?

Version 1.24.0 next to 1.25.0 gives €39.01 twice: nothing changed in the control between those two, and the app shows
exactly that. After an update that does change the plan, this is how you see what it means for your house before you
install it.

### How does HeatMind do on an official test building?

BOPTEST is a set of test buildings that researchers use to compare controllers. The example takes a house with a heat
pump, learns for three days and is then measured for seven cold days with three tariffs. It takes half a minute.

| | Usual controller | HeatMind |
|---|---|---|
| Costs | €42.80 | €32.10 |
| Electricity | 155.2 kWh | 138.9 kWh |
| Too cold | 1.7 °C·h | 2.8 °C·h |

A quarter cheaper, for an hour's worth of one degree more in a week. BOPTEST buildings only run on Linux; the other
examples work everywhere.

## Start from your own house

Open **Settings**, fill in the address of your Home Assistant and choose **Connect**. The app then shows your own rooms,
and *What if* can take a copy of your house as it is at this moment. With an access token it can also replay your past
week and tell you how many degrees the copy is off. You make a token in Home Assistant under your name, *Security*,
*Long-lived access tokens*.

Address and token stay on your computer, and so does everything that is copied from your house. HeatMind 1.49 or newer is
needed for an exact copy.

**Something odd?** *Control → Health → Copy debug report* works here too: for the simulated house, and with an access token
for your real one, also with its controls off. See [Reporting a problem](Troubleshooting.md#reporting-a-problem).

## Control your real house from the app

At first the app only watches your real house. With an access token there is a button **Controls off** at the top right.
Switch it on, confirm, and *Control* and *Diorama* in the app work as they do on your dashboard in Home Assistant.

- **Only HeatMind.** The app can change the switches, numbers, choices and times that belong to HeatMind, and start its
  actions: plan again, fit the model, put the previous model back, the learning mode, being away. It refuses everything else.
- **You see that it is on.** The label at the top turns pink. It stays on until you switch it off, also after a restart.
- **Every change is checked.** The app reads the control back from Home Assistant and says so when it did not follow.
  *Settings* lists the last changes with the old and the new value.
- **Not for AI assistants.** They have no way to it, whatever you allow them in the app.
- Fitting the model, the learning mode and putting a model back from the *Learning* tab need the token of an administrator.

## Research: look inside a test

A replay runs HeatMind day after day on weather and prices you choose, at full speed. Start one on the tab **Research**
with **New run…**.

- **Goals** has all the controls you know from Home Assistant. What you changed is marked and stored with the test. Next to
  them are a time programme per room, a heating curve, and **Learning**: HeatMind then fits its model at night on what the
  sensors measured, as in your house. That needs *Real comparison* and about five days of history.
- **Any month.** Under **New run…** choose the month in which the test begins, and a cold snap or a heatwave if you like: it
  comes on the third day, so the forecast can see it coming.
- **Hot water, ventilation, cooling and blinds** answer in a test with *Real comparison*. Switch them on under **Goals**. The
  tank cools down and is emptied by showers, the air gets fresher when the fan turns faster, floors cool, and a room behind a
  blind stays cooler. A table shows what they did with HeatMind and in the house without it: electricity, showers that got
  too cool, hours with stuffy air, and hours in which the cooling water was so cold that pipes can drip.
- **HeatMind** opens the pages of HeatMind itself for up to 40 moments of the test: predicted against measured, the learned
  model, the energy flows, health and the Diorama. Move the slider to go through the days. These pages only show; nothing
  in them changes the test.
- Every test in the library keeps its moments. A test that you share does not take them along, because room names are in them.

The simulated house on *Diorama* and *Control* learns too: every night at 03:15, and when you click **Fit now**.
It can have a hot water tank, a fan, cooling and blinds as well: tick them on the page **House**. HeatMind's controls for them
then appear on *Control* and in the Diorama, and **Twin** has the same table of what they did. Choose *July, heatwave* under
**Begins in** to see what HeatMind does on the hot days: closed blinds, the fan on at night, and cooling that stays dry.

## Let an AI assistant work with it

You can let Claude, an editor such as VS Code or Cursor, or an assistant of Home Assistant use the app. Then you ask a
question in your own words, and it sets up the tests, waits for them and explains the outcome:

> Use HeatMind Lab to find out whether a battery of 20 kWh pays off for my house, and compare it with better insulation.

![The switch for AI assistants](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/lab-settings.jpg)

### How it works

AI programs and tools talk to each other over MCP, the *Model Context Protocol*. HeatMind Lab is an MCP server: it
offers a list of things that can be asked. The AI program is the client: it reads that list and uses what it needs.

| Tool | What it does |
|---|---|
| `house_get` | the house in the app, and whether there is a copy of your own |
| `what_if_run`, `what_if_get` | ask *what if* and read the outcome, with the difference per day |
| `runs_list`, `run_get`, `runs_compare` | read and compare what is in the library |
| `boptest_run`, `boptest_sweep`, `replay_run` | start tests for research |

There is no tool that changes anything in your real house, or that reads it live. An assistant sees simulations, and
the copy that you made of your house yourself.

### Switch it on

1. Open **Settings** in the app and switch on **Access for AI assistants**. It is off until you do.
2. Choose your program. The page shows exactly what to paste where; **Copy** takes the key along.
3. Ask your question.

| Program | How it connects |
|---|---|
| Claude Code | one command in a terminal |
| Claude app on your computer | a few lines in its configuration; the Claude app starts the server itself. Not with the AppImage |
| VS Code, Cursor | a few lines in their MCP configuration |
| Home Assistant | the integration *Model Context Protocol Client*, with an address that has the key in it |
| Anything else that knows MCP | the address and the key |

### Claude on the web or on your phone

Claude in a browser runs on the internet and cannot reach a program on your computer. Nor should it: HeatMind Lab
refuses every address on the internet. Home Assistant can be the bridge, if Claude is already connected to it:

1. In HeatMind Lab, allow **my home network** and give the computer a fixed address in your router.
2. In Home Assistant, add the integration *Model Context Protocol Client* and paste the address from the app.
3. In Home Assistant, in the integration *Model Context Protocol* (without *Client*), choose *HeatMind Lab* as well.

Claude then finds the tools of the app among those of your home, as long as the app is open.

### What it may do is up to you

- **Start tests** or only read what is there.
- **Names of rooms** or not. Without them an assistant sees Room 1, Room 2 and so on. What it does see goes to the
  company behind that assistant, like everything you type there.
- **This computer** only, or also your home network. That connection is not encrypted, so use it at home only.
- **New key** locks out everybody at once. Connect the programs again that may stay.

The page also tells which program used it last, and when.

## Questions

**It says that the port is used by another program.** Choose another number under *Port* and connect the programs again.

**Home Assistant says it cannot connect.** The app has to be open, *my home network* has to be on, and the computer has
to have the same address as when you made the link. A firewall can be in the way too; on Fedora:

```bash
sudo firewall-cmd --add-port=8766/tcp --permanent
```

```bash
sudo firewall-cmd --reload
```

**It is slow.** HeatMind makes a new plan for every quarter of an hour, for every variant. Three days with three variants
take two to three minutes on a computer with four cores. Under *Settings* you choose how many run at the same time.

**Where are my tests?** On your computer only; *Settings* shows the folder. In the library you can share a test as a file
without names in it.
