from django.urls import path

from . import views

app_name = "orders"

urlpatterns = [
    path("preorder/", views.preorder_create, name="preorder_create"),
    path("sisaku/", views.sisaku_list, name="sisaku_list"),
    path("sisaku/<int:pk>/", views.sisaku_detail, name="sisaku_detail"),
    path("saya/", views.my_orders, name="my_orders"),
    path("masuk/", views.incoming_orders, name="incoming"),
    path("<int:pk>/", views.order_detail, name="detail"),
    path("<int:pk>/status/", views.update_status, name="update_status"),
    path("<int:pk>/pembayaran/", views.update_payment, name="update_payment"),
    path("<int:pk>/pembayaran/tandai/", views.mark_payment, name="mark_payment"),
    path("<int:pk>/pembayaran/konfirmasi-dp/", views.confirm_dp, name="confirm_dp"),
    path("<int:pk>/batal/", views.buyer_cancel, name="buyer_cancel"),
    path("<int:pk>/chat/", views.order_chat, name="chat"),
]
