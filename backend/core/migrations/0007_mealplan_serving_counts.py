from django.db import migrations, models


def copy_meal_choices(apps, schema_editor):
    MealPlan = apps.get_model("core", "MealPlan")
    database = schema_editor.connection.alias
    batch = []

    for plan in MealPlan.objects.using(database).all().iterator(chunk_size=500):
        for meal in ("breakfast", "lunch", "dinner"):
            value = getattr(plan, meal)
            setattr(plan, f"{meal}_servings", None if value is None else int(value))
        batch.append(plan)
        if len(batch) == 500:
            MealPlan.objects.using(database).bulk_update(
                batch,
                ["breakfast_servings", "lunch_servings", "dinner_servings"],
                batch_size=500,
            )
            batch.clear()

    if batch:
        MealPlan.objects.using(database).bulk_update(
            batch,
            ["breakfast_servings", "lunch_servings", "dinner_servings"],
            batch_size=500,
        )


def restore_meal_choices(apps, schema_editor):
    MealPlan = apps.get_model("core", "MealPlan")
    database = schema_editor.connection.alias
    batch = []

    for plan in MealPlan.objects.using(database).all().iterator(chunk_size=500):
        for meal in ("breakfast", "lunch", "dinner"):
            value = getattr(plan, f"{meal}_servings")
            setattr(plan, meal, None if value is None else value > 0)
        batch.append(plan)
        if len(batch) == 500:
            MealPlan.objects.using(database).bulk_update(
                batch,
                ["breakfast", "lunch", "dinner"],
                batch_size=500,
            )
            batch.clear()

    if batch:
        MealPlan.objects.using(database).bulk_update(
            batch,
            ["breakfast", "lunch", "dinner"],
            batch_size=500,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0006_member_is_global_manager_member_one_global_manager"),
    ]

    operations = [
        migrations.AddField(
            model_name="mealplan",
            name="breakfast_servings",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="mealplan",
            name="lunch_servings",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="mealplan",
            name="dinner_servings",
            field=models.PositiveSmallIntegerField(blank=True, null=True),
        ),
        migrations.RunPython(copy_meal_choices, restore_meal_choices),
        migrations.RemoveField(
            model_name="mealplan",
            name="breakfast",
        ),
        migrations.RemoveField(
            model_name="mealplan",
            name="lunch",
        ),
        migrations.RemoveField(
            model_name="mealplan",
            name="dinner",
        ),
        migrations.RenameField(
            model_name="mealplan",
            old_name="breakfast_servings",
            new_name="breakfast",
        ),
        migrations.RenameField(
            model_name="mealplan",
            old_name="lunch_servings",
            new_name="lunch",
        ),
        migrations.RenameField(
            model_name="mealplan",
            old_name="dinner_servings",
            new_name="dinner",
        ),
        migrations.AddConstraint(
            model_name="mealplan",
            constraint=models.CheckConstraint(
                condition=models.Q(("breakfast__isnull", True), ("breakfast__lte", 20), _connector="OR"),
                name="mealplan_breakfast_lte_20",
            ),
        ),
        migrations.AddConstraint(
            model_name="mealplan",
            constraint=models.CheckConstraint(
                condition=models.Q(("lunch__isnull", True), ("lunch__lte", 20), _connector="OR"),
                name="mealplan_lunch_lte_20",
            ),
        ),
        migrations.AddConstraint(
            model_name="mealplan",
            constraint=models.CheckConstraint(
                condition=models.Q(("dinner__isnull", True), ("dinner__lte", 20), _connector="OR"),
                name="mealplan_dinner_lte_20",
            ),
        ),
    ]
