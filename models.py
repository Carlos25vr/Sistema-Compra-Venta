from sqlalchemy import Column, Integer, String, Float, ForeignKey, DateTime, Date, Boolean
from sqlalchemy.orm import relationship
from database import Base
import datetime

class Producto(Base):
    __tablename__ = 'productos'
    id = Column(Integer, primary_key=True)
    nombre = Column(String(100), unique=True, nullable=False)
    descripcion = Column(String(200))
    categoria = Column(String(100))
    precio_venta = Column(Float, default=0.0)
    # Relación con las entradas (compras)
    compra_detalles = relationship('Compra_Detalle', back_populates='producto')

    def __repr__(self):
        return f'<Producto {self.nombre}>'

class Lote(Base):
    __tablename__ = 'lotes'
    id = Column(Integer, primary_key=True)
    # producto_id removed
    codigo = Column(String(50), unique=True, nullable=False)
    fecha_vencimiento = Column(Date)
    activo = Column(Boolean, default=True)
    
    # producto relationship removed
    compra_detalles = relationship('Compra_Detalle', back_populates='lote')
    venta_detalles = relationship('Venta_Detalle', back_populates='lote')
    ventas = relationship('Venta', back_populates='lote') # New: Link to main Invoice

class Cliente(Base):
    __tablename__ = 'clientes'
    id = Column(Integer, primary_key=True)
    nombre = Column(String(100), nullable=False)
    telefono = Column(String(20))
    correo = Column(String(100))
    
    ventas = relationship('Venta', back_populates='cliente_rel')

class CategoriaGasto(Base):
    __tablename__ = 'categoria_gastos'
    id = Column(Integer, primary_key=True)
    nombre = Column(String(100), unique=True, nullable=False)
    
    gastos = relationship('Gasto', back_populates='categoria')

class Gasto(Base):
    __tablename__ = 'gastos'
    id = Column(Integer, primary_key=True)
    descripcion = Column(String(200), nullable=False)
    monto = Column(Float, nullable=False)
    fecha = Column(DateTime, default=datetime.datetime.utcnow)
    categoria_id = Column(Integer, ForeignKey('categoria_gastos.id'), nullable=False)
    lote_id = Column(Integer, ForeignKey('lotes.id'), nullable=True) # Opcional: asociar gasto a un lote

    categoria = relationship('CategoriaGasto', back_populates='gastos')
    lote = relationship('Lote')

class Compra_Detalle(Base):
    __tablename__ = 'compra_detalles'
    id = Column(Integer, primary_key=True)
    lote_id = Column(Integer, ForeignKey('lotes.id'), nullable=False)
    producto_id = Column(Integer, ForeignKey('productos.id'), nullable=False) # New
    cantidad_inicial = Column(Integer, nullable=False)
    cantidad_actual = Column(Integer, nullable=False)
    precio_compra = Column(Float, nullable=False)
    fecha_compra = Column(DateTime, default=datetime.datetime.utcnow)

    lote = relationship('Lote', back_populates='compra_detalles')
    producto = relationship('Producto', back_populates='compra_detalles')

class Venta(Base):
    __tablename__ = 'ventas'
    id = Column(Integer, primary_key=True)
    numero_factura = Column(String(20), unique=True) # Formato '0001'
    fecha = Column(DateTime, default=datetime.datetime.utcnow)
    cliente = Column(String(100), nullable=True) # Opcional si hay cliente_id
    cliente_id = Column(Integer, ForeignKey('clientes.id'), nullable=True)
    lote_id = Column(Integer, ForeignKey('lotes.id'), nullable=True) # Lote asociado a la factura
    total = Column(Float, default=0.0)
    estado = Column(String(50), default='Abierta') # Abierta, Cerrada, Anulada

    cliente_rel = relationship('Cliente', back_populates='ventas')
    lote = relationship('Lote', back_populates='ventas')
    detalles = relationship('Venta_Detalle', back_populates='venta')
    abonos = relationship('Abonos', back_populates='venta')

class Venta_Detalle(Base):
    __tablename__ = 'venta_detalles'
    id = Column(Integer, primary_key=True)
    venta_id = Column(Integer, ForeignKey('ventas.id'), nullable=False)
    lote_id = Column(Integer, ForeignKey('lotes.id'), nullable=False)
    producto_id = Column(Integer, ForeignKey('productos.id'), nullable=False) # New
    cantidad = Column(Integer, nullable=False)
    precio_unitario = Column(Float, nullable=False)
    subtotal = Column(Float, nullable=False)

    venta = relationship('Venta', back_populates='detalles')
    lote = relationship('Lote', back_populates='venta_detalles')
    producto = relationship('Producto')

class Abonos(Base):
    __tablename__ = 'abonos'
    id = Column(Integer, primary_key=True)
    venta_id = Column(Integer, ForeignKey('ventas.id'), nullable=False)
    monto = Column(Float, nullable=False)
    metodo_pago = Column(String(50), default='Efectivo')
    referencia = Column(String(50), nullable=True) # New
    fecha = Column(DateTime, default=datetime.datetime.utcnow)

    venta = relationship('Venta', back_populates='abonos')
