# Recipes
Sets of values for different products, loaded in one go.

A machine often makes several products. The program is the same, but amounts, times and speeds differ. A **recipe** holds these values under one name.

The example [Shampoo plant](start:shampoo-plant) is a complete plant that works by recipe.

![Mixing plant that works by recipe](img/plant.png)

## Write a recipe

The program needs variables for the settings. It only reads them:

```st
PROGRAM PLC_PRG
VAR
    // settings, they come from the recipe
    Volume   : REAL := 250.0;           // ml
    Settle   : TIME := T#500ms;

    StartBtn : BOOL;
    Stopped  : BOOL := TRUE;
    Filling  : BOOL;
    Filled   : REAL;
END_VAR

IF StartBtn AND Stopped THEN
    Filled := 0.0;
    Filling := TRUE;
END_IF
IF Filling THEN
    Filled := Filled + 2.0;
    Filling := Filled < Volume;
END_IF
Stopped := NOT Filling;
END_PROGRAM
```

Each recipe is a cell of its own:

```st
RECIPE Shampoo_500ml
  Volume := 500.0;
  Settle := T#800ms;
END_RECIPE
```

```st
RECIPE Soap_250ml
  Volume := 250.0;
  Settle := T#300ms;
END_RECIPE
```

- Each line gives a fixed value to one variable. Calculations are not possible here.
- Running the cell checks the recipe, but does not load it yet.

## Load a recipe

With a command:

```st
LOAD Shampoo_500ml;
SHOW Volume, Settle;
```

All values are checked first, and then written in one cycle. If one of them does not fit, none is written. So the machine never works with a mixture of two recipes.

On a dashboard:

```st
RUN;

DASHBOARD 'Filling'
  RECIPES 'Product' : Shampoo_500ml, Soap_250ml (ENABLE := Stopped);
  BUTTON  'Start'   : StartBtn (COLOR := GREEN, ENABLE := Stopped);
  VALUE   'Filled'  : Filled (UNIT := 'ml');
END_DASHBOARD
```

The operator chooses a product and sees which values would change. Nothing happens until **Load** is pressed. `ENABLE := Stopped` allows this only while the machine stands still.

## Let the operator change recipes

Add `EDIT := EditMode` with a `BOOL` variable. While it is TRUE, the buttons **New…** and **Change** appear:

- **New…** makes a new recipe. It begins with the values of the chosen one.
- **Change** changes a recipe. The old values are kept as an older version.
- **Save** saves it. The machine keeps its values until you press **Load**.

> **In the browser, saved recipes last until you reload the page.**

## Good to know

- `RESET` brings back the initial values of the program. To keep the values of the recipe, declare the settings under `VAR RETAIN`.
- If the program itself writes a variable, it overwrites the value from the recipe. Use recipes only for variables that the program reads.
