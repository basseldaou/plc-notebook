# Recipes
Sets of values for different products, loaded in one go.

A machine often makes several products. The program is the same, but amounts, times and speeds differ. A **recipe** holds these values under one name.

The example [Shampoo plant](start:shampoo-plant) is a complete plant that works by recipe.

![Mixing plant that works by recipe](img/plant.png)

## Write a recipe

The program needs variables for the settings. It only reads them:

```st
PROGRAM PLC_PRG
VAR_INPUT
    // settings, they come from the recipe
    i_fVolume   : REAL := 250.0;    // ml
    i_tSettle   : TIME := T#500ms;

    i_bStartBtn : BOOL;
END_VAR
VAR_OUTPUT
    q_bStopped : BOOL := TRUE;
    q_bFilling : BOOL;
    q_fFilled  : REAL;
END_VAR
VAR
    // Values of the outputs, kept until the next cycle
    s_bStopped : BOOL := TRUE;
    s_bFilling : BOOL;
    s_fFilled  : REAL;
END_VAR
VAR_TEMP
    // Local copies of the inputs
    t_fVolume   : REAL;
    t_bStartBtn : BOOL;
END_VAR

// Read the inputs
t_fVolume := i_fVolume;
t_bStartBtn := i_bStartBtn;

IF t_bStartBtn AND s_bStopped THEN
    s_fFilled := 0.0;
    s_bFilling := TRUE;
END_IF
IF s_bFilling THEN
    s_fFilled := s_fFilled + 2.0;
    s_bFilling := s_fFilled < t_fVolume;
END_IF
s_bStopped := NOT s_bFilling;

// Write the outputs
q_bStopped := s_bStopped;
q_bFilling := s_bFilling;
q_fFilled := s_fFilled;
END_PROGRAM
```

Each recipe is a cell of its own:

```st
RECIPE Shampoo_500ml
  i_fVolume := 500.0;
  i_tSettle := T#800ms;
END_RECIPE
```

```st
RECIPE Soap_250ml
  i_fVolume := 250.0;
  i_tSettle := T#300ms;
END_RECIPE
```

- Each line gives a fixed value to one variable. Calculations are not possible here.
- Running the cell checks the recipe, but does not load it yet.

## Load a recipe

With a command:

```st
LOAD Shampoo_500ml;
SHOW i_fVolume, i_tSettle;
```

All values are checked first, and then written in one cycle. If one of them does not fit, none is written. So the machine never works with a mixture of two recipes.

On a dashboard:

```st
RUN;

DASHBOARD 'Filling'
  RECIPES 'Product' : Shampoo_500ml, Soap_250ml (ENABLE := q_bStopped);
  BUTTON  'Start'   : i_bStartBtn (COLOR := GREEN, ENABLE := q_bStopped);
  VALUE   'Filled'  : q_fFilled (UNIT := 'ml');
END_DASHBOARD
```

The operator chooses a product and sees which values would change. Nothing happens until **Load** is pressed. `ENABLE := q_bStopped` allows this only while the machine stands still.

## Let the operator change recipes

Add `EDIT := i_bEditMode` with a `BOOL` variable. While it is TRUE, the buttons **New…** and **Change** appear:

- **New…** makes a new recipe. It begins with the values of the chosen one.
- **Change** changes a recipe. The old values are kept as an older version.
- **Save** saves it. The machine keeps its values until you press **Load**.

> **In the browser, saved recipes last until you reload the page.**

## Good to know

- `RESET` brings back the initial values of the program. To keep the values of the recipe, declare the settings under `VAR RETAIN`.
- If the program itself writes a variable, it overwrites the value from the recipe. Use recipes only for variables that the program reads.
