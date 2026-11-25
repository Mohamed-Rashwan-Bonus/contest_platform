from django.contrib import admin
from django.urls import path
from core import views

urlpatterns = [
    path('', views.app, name='app'),
    path('api/health', views.health_view),
    path('api/login', views.login_view),
    path('api/state', views.state_view),
    path('api/start', views.start_view),
    path('api/draft', views.draft_view),
    path('api/submit', views.submit_view),
    path('api/leaderboard', views.leaderboard_view),
    path('dashboard/', views.dashboard, name='dashboard'),
    path('dashboard/export.csv', views.export_csv),
    path('dashboard/export.xlsx', views.export_xlsx),
    path('dashboard/assignments.csv', views.assignments_csv),
    path('dashboard/teams.csv', views.teams_csv),
    path('dashboard/questions_template.csv', views.questions_template),
    path('api/admin/overview', views.admin_overview),
    path('api/admin/control', views.admin_control),
    path('admin/', admin.site.urls),
]
