from django.urls import path
from . import views
from .views import save_workflow, upload_file,delete_file


urlpatterns = [

    path("", views.request_list, name="request_list"),

    path("neu/", views.request_create, name="request_create"),

    # Router (öffnet richtige Seite je nach Rolle)
    path("request/<int:pk>/", views.request_open, name="request_open"),

    # direkte Seiten
    path("<int:pk>/bearbeiten/", views.request_update, name="request_update"),
    path("<int:pk>/review/", views.request_review, name="request_review"),

    # HTMX
    path("load-options/", views.load_child_options, name="load_options"),

    path(
        "request/<int:pk>/status-update/",
        views.request_status_update,
        name="request_status_update"
    ),

    path(
        "request/<int:pk>/status-dropdown/",
        views.request_status_dropdown,
        name="request_status_dropdown"
    ),

    path(
        "request/<int:pk>/technician/",
        views.request_technician_update,
        name="request_technician_update"
    ),

    path("<int:pk>/save-workflow/", save_workflow, name="save_workflow"),
    path("<int:pk>/upload-file/", upload_file, name="upload_file"),
    path("file/<int:file_id>/delete/", delete_file, name="delete_file"),

    path(
        "production/add-row/<int:pk>/<str:type_code>/",
        views.add_production_row,
        name="add_production_row"
    ),

    path(
        "production/save/<int:pk>/",
        views.save_production,
        name="save_production"
    ),

    path("request/<int:pk>/add-message/", views.add_message, name="add_message"),
]