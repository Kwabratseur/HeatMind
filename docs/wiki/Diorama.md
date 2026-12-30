# Diorama, the guided tour and the explanations

Diorama is the third page of the dashboard, next to House and Control. It shows your own house, the
plan and the choices HeatMind has, as one 3D model that rearranges itself per question you ask it.
Rooms, floors and devices come from your own setup; what you don't have is left out.

![Diorama: the house taken apart](https://raw.githubusercontent.com/Kwabratseur/heatmind-dashboard/main/docs/images/diorama-house.jpg)

All pictures on this page show an example house.

## Open it

Update [heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) to 1.17 or newer (the
tour needs 1.20). A button **Diorama** then appears on the page card, next to House and MPC. To open
it directly, use a page card with `page: diorama`:

```yaml
type: custom:heatmind-page
page: diorama
```

It needs a browser with WebGL: any recent Chrome, Edge or Firefox, or Safari 16.4 or newer. The Home
Assistant app on a phone uses the same.

## Start with the tour

The **question mark** at the top opens a tour of about two minutes and a list of questions. House and
Control have one too. Every step points at the real control and either does what it describes or asks
you to do it. The tour changes no settings, and Esc or the cross stops it.

![A step of the tour](https://raw.githubusercontent.com/Kwabratseur/heatmind-dashboard/main/docs/images/diorama-tour.jpg)

## Explain every field

*Explain every field*, in the same menu, tells you what anything on the page is. Point at a field, a button, a line in a
chart or a part of the Diorama; on a phone, tap it. A card says:

- what it is and what it changes;
- what each choice means, and what a good value is;
- the value it has now, the value it starts with, and the entity in Home Assistant.

Buttons do nothing while the explanation is open, so you can point and click without changing your heating. Some have
*Go there*, to go on in another tab. Close it with the cross or Esc.

**Looking for something?** Type a word behind the question mark, such as *price*, *night* or *legionella*. A result
opens the right tab and points at the field.

Every card you put on your own dashboard has the question mark too: battery, car, hot water, thermostat and the others.
The setup screens of the integration explain each field below it.

![Explain every field, on the Thermal goals tab](https://raw.githubusercontent.com/Kwabratseur/heatmind-dashboard/main/docs/images/explain.jpg)

## Questions and where the answer is

The questions in the tour's menu take you to the place with the answer:

| Question | Where it takes you |
|---|---|
| Why is HeatMind doing this now? | the line at the top, and the same line for a later hour |
| Does every room get warm enough? | view Time: every room as a street of 48 hours, then the room furthest behind |
| Where does the heat go? | view Energy: from source to outside, then what the walls and floors hold |
| What does the battery earn? | view Battery: what each piece of energy cost and when it is used |
| Could it be cheaper? | view Choices: every mode with its costs and comfort |
| What does HeatMind save? | view Twin: the same house with and without HeatMind |
| Is the model right? | view Learning: predicted against measured |
| Why is a room too cold? (Control) | the charts of that room, then the checks on Health |
| How do I get a lower bill? (Control) | the comparison of the profiles, then the sliders |
| What did it really save? (Control) | the savings per week and month |

## Move around

| | Mouse and keyboard | Phone |
|---|---|---|
| Turn | drag, or the arrow keys; Shift and an arrow is a quarter turn | swipe, or the round buttons at the sides: a tap is a quarter turn, holding keeps turning |
| Closer or further | scroll | pinch |
| Move and twist | | two fingers |
| Open a room | click it | tap it |
| Only the house | the button with the corners, Esc to go back | the same button |
| Choose a view | the bar at the bottom, or 1 to 9 | the bar at the bottom; swipe it for more |
| Let time run | play, or the space bar | play |

![Diorama on a phone](https://raw.githubusercontent.com/Kwabratseur/heatmind-dashboard/main/docs/images/diorama-phone.jpg)

A click or tap in the model never changes a setting. The controls beside it do (on a phone behind the
button **Controls**).

## The views

| View | What you see |
|---|---|
| **House** | the floor of a room has the colour of its temperature now; the back wall shows 48 hours, with your setpoint as a white line; the ring in the garden is the power price. *Take apart* shows the heat between rooms, *Cut through* opens the side you look from |
| **Flat** | every room and device as an ordinary chart |
| **Time** | the same plan as a city: a street per room, a block per hour |
| **Power** | a 24-hour clock per device, around the power price |
| **Battery** | every grain is a piece of energy: gold came from the sun, any other colour is the price paid |
| **Heat** | rooms, walls, floors and the heat between them |
| **Energy** | power and heat in one diagram, joined by the heat source, in three layouts; gas and district heat are a flow of their own |
| **Week** | the coming seven days: price, weather and use |
| **Choices** | every profile HeatMind worked out, by costs and comfort |
| **Twin** | the same house on the normal schedule, next to yours |
| **Learning** | predicted against measured, per room |

## Heat that comes from the water

With a buffer, underfloor heating or large radiators, the pump goes on bringing warm water round after the
heat pump stops. The rooms then get heat that no device makes at that moment. In the Energy view this
is **Warm water in the pipes**; on the House page it is *Heating water (stored heat)*.

HeatMind learns from warming up and cooling down how much heat the water holds. That takes one or two
heating periods and needs a sensor for the temperature of the water leaving the heat pump. Without it, or in
the first days, that heat is part of *unexplained*.

## Unexplained heat

Measured, estimated and learned values never add up exactly. What is left over at one moment is mostly heat that
went into the floors, walls and furniture, or came out of them: over a day that adds up to about zero. It is shown
as **Into floors and walls** or **From floors and walls**, on the House page as *Thermal mass*.

Only what the whole house has over for 24 hours is called **Unexplained**: an open window, or a radiator or stove
HeatMind does not know about. It should be small. When it stays above a few hundred watts, check the power sensor
of the heat pump and look for a radiator that is not in the settings.

## What is measured and what is worked out

- Temperatures, power and charge are measured where you have a sensor. An hour without a reading stays empty.
- Heat between rooms and out of the walls is worked out with the [model HeatMind learned](How-it-works.md).
- Which energy leaves a battery first can't be measured. The page assumes first in, first out.
- Right of *now* everything is the plan, and the plan changes every 15 minutes.
