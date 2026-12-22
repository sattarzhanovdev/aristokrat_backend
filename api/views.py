from django.db.models import Q
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, generics, viewsets
from rest_framework.pagination import PageNumberPagination

from billing.auth import issue_token
from billing.models import BillingState

from .models import (
    SimpleUser, House, Entrance, Apartment, Device
)
from .serializers import (
    SimpleUserSerializer,
    HouseSerializer, EntranceSerializer,
    ApartmentSerializer, ApartmentListSerializer
)


# ---------- AUTH ----------

class LoginView(APIView):
    permission_classes = []

    def post(self, request):
        login = request.data.get("login")
        password = request.data.get("password")

        user = SimpleUser.objects.filter(
            login=login,
            password=password,
            is_active=True
        ).first()

        if not user:
            return Response({"message": "Неверный логин или пароль"}, status=401)

        data = SimpleUserSerializer(user).data
        # токен для защищённых API (счета, админ-панель) и сводка по счетам:
        # приложение по ней решает, показывать ли экран блокировки
        data["token"] = issue_token(user)
        data["billing"] = BillingState(user).as_dict()
        return Response(data)


# ---------- APARTMENTS ----------

class ApartmentPagination(PageNumberPagination):
    page_size = 50


class ApartmentViewSet(viewsets.ModelViewSet):
    queryset = Apartment.objects.select_related("entrance", "entrance__house")
    serializer_class = ApartmentSerializer
    pagination_class = ApartmentPagination

    def get_serializer_class(self):
        return ApartmentListSerializer if self.action == "list" else ApartmentSerializer

    def get_queryset(self):
        """Фильтры списка: ?entrance=2 (номер подъезда), ?house=1, ?search=12 (номер квартиры или имя)."""
        qs = super().get_queryset()
        if self.action != "list":
            return qs
        params = self.request.query_params
        entrance = (params.get("entrance") or "").strip()
        if entrance.isdigit():
            qs = qs.filter(entrance__number=int(entrance))
        house = (params.get("house") or "").strip()
        if house.isdigit():
            qs = qs.filter(entrance__house__number=int(house))
        search = (params.get("search") or "").strip()
        if search:
            qs = qs.filter(Q(number__istartswith=search) | Q(owner_name__icontains=search))
        return qs


# ---------- LISTS ----------

class HouseList(generics.ListAPIView):
    queryset = House.objects.all().order_by("number")
    serializer_class = HouseSerializer


class EntranceList(generics.ListAPIView):
    serializer_class = EntranceSerializer

    def get_queryset(self):
        house = self.request.query_params.get("house")
        qs = Entrance.objects.select_related("house")
        return qs.filter(house__number=house) if house else qs


# ---------- DEVICES ----------

class DeviceByEntranceView(APIView):
    permission_classes = []

    def get(self, request, no, kind):
        dev, _ = Device.objects.get_or_create(kind=kind, entrance_no=no)
        return Response(dev.state)

    def post(self, request, no, kind):
        dev, _ = Device.objects.get_or_create(kind=kind, entrance_no=no)
        dev.state = bool(request.data.get("state"))
        dev.save()
        return Response(dev.state)


class DeviceGlobalView(APIView):
    permission_classes = []

    def get(self, request, kind):
        dev, _ = Device.objects.get_or_create(kind=kind, entrance_no=None)
        return Response(dev.state)

    def post(self, request, kind):
        dev, _ = Device.objects.get_or_create(kind=kind, entrance_no=None)
        dev.state = bool(request.data.get("state"))
        dev.save()
        return Response(dev.state)
