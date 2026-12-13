from django.contrib import admin
from . import models
for m in (models.Member, models.Month, models.Deposit, models.MealRecord, models.MealPlan,
          models.Shopping, models.ShoppingItem, models.ShopSchedule, models.ListItem):
    admin.site.register(m)
