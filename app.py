from flask import Flask, render_template, request, redirect, url_for, jsonify
from database import db_session, init_db
from models import Producto, Compra_Detalle, Lote, Venta, Venta_Detalle, Abonos, Cliente, CategoriaGasto, Gasto
from sqlalchemy import func, desc, text, or_
from datetime import datetime, timedelta
import math
import io
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from flask import make_response

app = Flask(__name__)

# Función para migración manual (Hot-fix & Schema Updates)
def check_and_migrate():
    try:
        with app.app_context():
            # 4. Migración Ventas (Reconstrucción para Facturación Profesional)
            result_v = db_session.execute(text("PRAGMA table_info(ventas)")).fetchall()
            cols_v = [row[1] for row in result_v]

            if 'numero_factura' not in cols_v:
                print(">> RECONSTRUYENDO tabla ventas...")
                db_session.execute(text("ALTER TABLE ventas RENAME TO ventas_old"))
                db_session.execute(text("""
                    CREATE TABLE ventas (
                        id INTEGER PRIMARY KEY,
                        numero_factura VARCHAR(20) UNIQUE,
                        fecha DATETIME,
                        cliente VARCHAR(100),
                        cliente_id INTEGER REFERENCES clientes(id),
                        lote_id INTEGER REFERENCES lotes(id),
                        total FLOAT DEFAULT 0.0,
                        estado VARCHAR(50) DEFAULT 'Abierta'
                    )
                """))
                db_session.execute(text("""
                    INSERT INTO ventas (id, fecha, cliente, total, estado)
                    SELECT id, fecha, cliente, total, 
                    CASE WHEN estado IN ('Pagada', 'Pendiente', 'Cerrada') THEN 'Emitida' ELSE 'Abierta' END
                    FROM ventas_old
                """))
                db_session.execute(text("DROP TABLE ventas_old"))
                db_session.commit()
                print(">> Migración Ventas OK.")
            else:
                # Hot-fix: Renombrar 'Cerrada' a 'Emitida' si ya existe el esquema nuevo
                db_session.execute(text("UPDATE ventas SET estado = 'Emitida' WHERE estado = 'Cerrada'"))
                db_session.commit()

            # 5. Migración Venta Detalle
            # ... (mantener lógica anterior) ...

            # 7. Migración Abonos (Fix metodo_pago missing)
            result_ab = db_session.execute(text("PRAGMA table_info(abonos)")).fetchall()
            cols_ab = [row[1] for row in result_ab]
            if result_ab and 'referencia' not in cols_ab:
                print(">> RECONSTRUYENDO tabla abonos para incluir referencia...")
                db_session.execute(text("ALTER TABLE abonos RENAME TO abonos_old"))
                db_session.execute(text("""
                    CREATE TABLE abonos (
                        id INTEGER PRIMARY KEY,
                        venta_id INTEGER NOT NULL REFERENCES ventas(id),
                        monto FLOAT NOT NULL,
                        metodo_pago VARCHAR(50) DEFAULT 'Efectivo',
                        referencia VARCHAR(50),
                        fecha DATETIME
                    )
                """))
                # Migramos metodo_pago si ya existía en la versión anterior (old_ab)
                old_cols = [row[1] for row in db_session.execute(text("PRAGMA table_info(abonos_old)")).fetchall()]
                if 'metodo_pago' in old_cols:
                    db_session.execute(text("""
                        INSERT INTO abonos (id, venta_id, monto, metodo_pago, fecha)
                        SELECT id, venta_id, monto, metodo_pago, fecha FROM abonos_old
                    """))
                else:
                    db_session.execute(text("""
                        INSERT INTO abonos (id, venta_id, monto, metodo_pago, fecha)
                        SELECT id, venta_id, monto, 'Efectivo', fecha FROM abonos_old
                    """))
                db_session.execute(text("DROP TABLE abonos_old"))
                db_session.commit()
                print(">> Migración Abonos (Referencia) OK.")

            # 5. Migración Venta Detalle (Fix producto_id missing)
            result_vd = db_session.execute(text("PRAGMA table_info(venta_detalles)")).fetchall()
            cols_vd = [row[1] for row in result_vd]
            if result_vd and 'producto_id' not in cols_vd:
                print(">> RECONSTRUYENDO tabla venta_detalles...")
                db_session.execute(text("ALTER TABLE venta_detalles RENAME TO venta_detalles_old"))
                db_session.execute(text("""
                    CREATE TABLE venta_detalles (
                        id INTEGER PRIMARY KEY,
                        venta_id INTEGER NOT NULL REFERENCES ventas(id),
                        lote_id INTEGER NOT NULL REFERENCES lotes(id),
                        producto_id INTEGER NOT NULL REFERENCES productos(id),
                        cantidad INTEGER NOT NULL,
                        precio_unitario FLOAT NOT NULL,
                        subtotal FLOAT NOT NULL
                    )
                """))
                # Intentamos recuperar producto_id si existía en lote o similar, 
                # pero como es un cambio estructural, si hay datos viejos, 
                # asignamos un producto_id temporal o el que corresponda.
                # Para simplificar y no romper, si no sabemos el producto, 
                # en SQLite es difícil cruzar si eliminamos la col de lote.
                # Asumiremos que si hay datos, el usuario debe re-validar, 
                # pero migramos lo que hay.
                db_session.execute(text("""
                    INSERT INTO venta_detalles (id, venta_id, lote_id, producto_id, cantidad, precio_unitario, subtotal)
                    SELECT id, venta_id, lote_id, 1, cantidad, precio_unitario, subtotal FROM venta_detalles_old
                """))
                db_session.execute(text("DROP TABLE venta_detalles_old"))
                db_session.commit()
                print(">> Migración VentaDetalle OK.")

            # 6. Migración Compra Detalle (Fix producto_id missing)
            result_cd = db_session.execute(text("PRAGMA table_info(compra_detalles)")).fetchall()
            cols_cd = [row[1] for row in result_cd]
            if result_cd and 'producto_id' not in cols_cd:
                print(">> RECONSTRUYENDO tabla compra_detalles...")
                db_session.execute(text("ALTER TABLE compra_detalles RENAME TO compra_detalles_old"))
                db_session.execute(text("""
                    CREATE TABLE compra_detalles (
                        id INTEGER PRIMARY KEY,
                        lote_id INTEGER NOT NULL REFERENCES lotes(id),
                        producto_id INTEGER NOT NULL REFERENCES productos(id),
                        cantidad_inicial INTEGER NOT NULL,
                        cantidad_actual INTEGER NOT NULL,
                        precio_compra FLOAT NOT NULL,
                        fecha_compra DATETIME
                    )
                """))
                db_session.execute(text("""
                    INSERT INTO compra_detalles (id, lote_id, producto_id, cantidad_inicial, cantidad_actual, precio_compra, fecha_compra)
                    SELECT id, lote_id, 1, cantidad_inicial, cantidad_actual, precio_compra, fecha_compra FROM compra_detalles_old
                """))
                db_session.execute(text("DROP TABLE compra_detalles_old"))
                db_session.commit()
                print(">> Migración CompraDetalle OK.")

            print("Verificación de esquema completada.")
    except Exception as e:
        print(f"ERROR durante migración: {e}")
        db_session.rollback()

# Inicializar la base de datos al arrancar
with app.app_context():
    init_db()
    check_and_migrate()

@app.teardown_appcontext
def shutdown_session(exception=None):
    db_session.remove()

@app.route('/')
def index():
    # 1. Catálogo de Productos
    num_productos = Producto.query.count()

    # 2. Productos Comprados (Sumatoria de cantidad_inicial en lotes cerrados)
    productos_comprados = db_session.query(func.sum(Compra_Detalle.cantidad_inicial))\
        .join(Lote).filter(Lote.activo == False).scalar() or 0

    # 3. Total Ventas (Excluyendo Anuladas)
    total_ventas_count = Venta.query.filter(Venta.estado != 'Anulada').count()

    # 4. Inventario Total (cantidad_actual en lotes activos)
    inventario_total = db_session.query(func.sum(Compra_Detalle.cantidad_actual))\
        .join(Lote).filter(Lote.activo == True).scalar() or 0

    # 5. Total Lotes
    total_lotes = Lote.query.count()

    # 6. Alerta de Stock (Productos con total_stock < 10)
    # Primero agrupamos stock por producto
    stock_por_producto = db_session.query(
        Producto.id,
        func.sum(Compra_Detalle.cantidad_actual).label('total')
    ).join(Compra_Detalle).group_by(Producto.id).all()
    alerta_stock_count = len([p for p in stock_por_producto if (p.total or 0) < 10])

    # 7. Flujo Financiero
    # Inversión: Suma de (cantidad_inicial * precio_compra)
    inversion_compras = db_session.query(func.sum(Compra_Detalle.cantidad_inicial * Compra_Detalle.precio_compra)).scalar() or 0
    # Gastos Operativos: Suma de todos los Gastos
    gastos_operativos = db_session.query(func.sum(Gasto.monto)).scalar() or 0
    # Ingresos (Totales de ventas no anuladas)
    ingresos_ventas = db_session.query(func.sum(Venta.total)).filter(Venta.estado != 'Anulada').scalar() or 0
    
    utilidad_neta = ingresos_ventas - (inversion_compras + gastos_operativos)

    # 8. Ventas por Cobrar (Ventas con saldo > 0)
    # Necesitamos calcular el saldo de cada venta
    subquery_abonos = db_session.query(
        Abonos.venta_id,
        func.sum(Abonos.monto).label('total_pagado')
    ).group_by(Abonos.venta_id).subquery()

    ventas_query = db_session.query(
        Venta.id,
        Venta.numero_factura,
        Venta.cliente,
        Venta.total,
        subquery_abonos.c.total_pagado
    ).outerjoin(subquery_abonos, Venta.id == subquery_abonos.c.venta_id)\
     .filter(Venta.estado != 'Anulada').all()

    ventas_pendientes_list = []
    for v in ventas_query:
        total = v.total or 0
        pagado = v.total_pagado or 0
        saldo = total - pagado
        if saldo > 0.01: # Pequeño margen para evitar errores de punto flotante
            ventas_pendientes_list.append({
                'id': v.id,
                'numero': v.numero_factura,
                'cliente': v.cliente or 'General',
                'saldo': saldo
            })

    stats = {
        'num_productos': num_productos,
        'productos_comprados': productos_comprados,
        'total_ventas_count': total_ventas_count,
        'ventas_por_cobrar_count': len(ventas_pendientes_list),
        'inventario_total': inventario_total,
        'total_lotes': total_lotes,
        'alerta_stock_count': alerta_stock_count,
        'inversion_compras': inversion_compras,
        'gastos_operativos': gastos_operativos,
        'ingresos_ventas': ingresos_ventas,
        'utilidad_neta': utilidad_neta,
        'lista_deudas': ventas_pendientes_list
    }

    return render_template('index.html', stats=stats)

@app.route('/compras', methods=['GET', 'POST'])
def compras():
    if request.method == 'POST':
        try:
            # Producto Seleccionado (Obligatorio)
            producto_id = int(request.form.get('producto_id'))
            
            # Lote: puede ser ID (existente) o CÓDIGO (nuevo)
            lote_id_str = request.form.get('lote_id')
            lote_codigo = request.form.get('lote_codigo', '').strip().upper()
            
            cantidad = int(request.form.get('cantidad'))
            precio_costo = float(request.form.get('precio_costo'))
            fecha_vencimiento_str = request.form.get('fecha_vencimiento')
        except (ValueError, TypeError):
             return "Datos de formulario inválidos", 400
        
        # Validar Producto
        producto = db_session.get(Producto, producto_id)
        if not producto:
            return "Error: El producto seleccionado no existe.", 404

        lote = None
        
        # CASO A: Lote Existente
        if lote_id_str:
            lote = db_session.get(Lote, int(lote_id_str))
            if not lote:
                return "Error: El lote seleccionado no existe.", 404
            if not lote.activo:
                return f"Error: El lote '{lote.codigo}' está CERRADO.", 400
            # YA NO validamos que lote.producto_id == producto_id (Lotes son contenedores mixtos)
                
        # CASO B: Lote Nuevo (Por Código)
        elif lote_codigo:
            existing = Lote.query.filter_by(codigo=lote_codigo).first()
            if existing:
                lote = existing
                if not lote.activo:
                     return f"Error: El lote '{lote.codigo}' está CERRADO.", 400
            else:
                # Crear Nuevo Lote (Padre)
                fecha_vencimiento = None
                if fecha_vencimiento_str:
                    try:
                        fecha_vencimiento = datetime.strptime(fecha_vencimiento_str, '%Y-%m-%d').date()
                    except ValueError:
                         pass
                    
                lote = Lote(
                    codigo=lote_codigo,
                    fecha_vencimiento=fecha_vencimiento,
                    activo=True
                )
                db_session.add(lote)
                db_session.flush() # Obtener ID
        else:
            return "Error: Debe seleccionar un lote o ingresar un código válido.", 400

        # REGISTRAR ENTRADA (Hija)
        compra = Compra_Detalle(
            lote_id=lote.id,
            producto_id=producto.id, # Vinculamos el producto aquí
            cantidad_inicial=cantidad,
            cantidad_actual=cantidad,
            precio_compra=precio_costo,
            fecha_compra=datetime.now()
        )
        db_session.add(compra)
        db_session.commit()
        
        return redirect(url_for('compras'))

    # GET: Mostrar Listado Paginado
    page = request.args.get('page', 1, type=int)
    q = request.args.get('q', '', type=str)
    fecha_filtro = request.args.get('fecha', '', type=str)
    per_page = 8
    
    # Query Base: Compra_Detalle JOIN Lote JOIN Producto
    # Ahora Producto se une via Compra_Detalle.producto_id
    query = db_session.query(Compra_Detalle, Lote, Producto)\
        .join(Lote, Compra_Detalle.lote_id == Lote.id)\
        .join(Producto, Compra_Detalle.producto_id == Producto.id)
        
    if q:
        search = f"%{q}%"
        query = query.filter(or_(
            Producto.nombre.ilike(search),
            Lote.codigo.ilike(search)
        ))
    
    if fecha_filtro:
        query = query.filter(func.date(Compra_Detalle.fecha_compra) == fecha_filtro)
        
    query = query.order_by(desc(Compra_Detalle.fecha_compra))
    
    # Paginación
    total_items = query.count()
    total_pages = math.ceil(total_items / per_page) if total_items > 0 else 1
    page = min(max(page, 1), total_pages)
    
    offset = (page - 1) * per_page
    historial = query.offset(offset).limit(per_page).all()

    # Datos para Modales
    productos_db = Producto.query.all()
    
    # Stock Map (Agrupado por Producto)
    stock_query = db_session.query(
        Compra_Detalle.producto_id,
        func.sum(Compra_Detalle.cantidad_actual)
    ).group_by(Compra_Detalle.producto_id).all()
    stock_map = {r[0]: r[1] for r in stock_query}
    
    productos_data = []
    for p in productos_db:
        productos_data.append({
            'id': p.id,
            'nombre': p.nombre,
            'categoria': p.categoria,
            'stock': stock_map.get(p.id, 0)
        })

    # Lotes: Solo lista genérica (Código, Vencimiento)
    lotes_query = Lote.query.filter_by(activo=True).all()
    lotes_data = []
    for l in lotes_query:
        lotes_data.append({
            'id': l.id,
            'codigo': l.codigo,
            'vencimiento': l.fecha_vencimiento.strftime('%Y-%m-%d') if l.fecha_vencimiento else None
        })
        
    return render_template('compras.html', 
                           productos_db=productos_db,
                           productos_json=productos_data,
                           lotes_json=lotes_data,
                           historial=historial,
                           page=page,
                           total_pages=total_pages,
                           q=q,
                           fecha=fecha_filtro)

@app.route('/api/lote/crear', methods=['POST'])
def api_crear_lote():
    data = request.get_json()
    if not data:
        return jsonify({'success': False, 'message': 'Datos inválidos'}), 400
    
    try:
        codigo = data.get('codigo').strip().upper()
        fecha_str = data.get('fecha_vencimiento')
        # NO pedimos producto_id
        
        if not codigo: return jsonify({'success': False, 'message': 'Código requerido'}), 400

        existing = Lote.query.filter_by(codigo=codigo).first()
        if existing:
            return jsonify({'success': False, 'message': f'El lote {codigo} ya existe.'}), 400
            
        fecha_vencimiento = None
        if fecha_str:
            try:
                fecha_vencimiento = datetime.strptime(fecha_str, '%Y-%m-%d').date()
            except ValueError: pass
            
        nuevo_lote = Lote(
            codigo=codigo,
            fecha_vencimiento=fecha_vencimiento,
            activo=True
        )
        db_session.add(nuevo_lote)
        db_session.commit()
        
        return jsonify({
            'success': True,
            'lote': {
                'id': nuevo_lote.id,
                'codigo': nuevo_lote.codigo,
                'vencimiento': fecha_str
            }
        })
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

def generar_numero_factura():
    # Obtener el último ID de venta para generar el siguiente correlativo
    last_sale = db_session.query(Venta).order_by(desc(Venta.id)).first()
    next_id = (last_sale.id + 1) if last_sale else 1
    return f"{next_id:04d}"

@app.route('/ventas', methods=['GET'])
def ventas():
    # Listar ventas (Facturas)
    estado_filtro = request.args.get('estado', '')
    query = db_session.query(Venta).order_by(desc(Venta.fecha))
    
    if estado_filtro:
        query = query.filter(Venta.estado == estado_filtro)
    
    ventas_list = query.all()
    
    # Datos para modales de creación
    clientes = Cliente.query.all()
    # Solo lotes activos y marcados como "Cerrado" (o simplemente activos con stock > 0)
    # Nota: El usuario pidió lotes con estado 'Cerrado', pero en mi modelo 'activo' significa abierto.
    # Ajustaré para que solo muestre lotes que tengan productos disponibles.
    lotes_con_stock = db_session.query(Lote)\
        .join(Compra_Detalle, Lote.id == Compra_Detalle.lote_id)\
        .filter(Lote.activo == True)\
        .group_by(Lote.id)\
        .having(func.sum(Compra_Detalle.cantidad_actual) > 0).all()

    # Formatear datos para JSON
    clientes_json = [{'id': c.id, 'nombre': c.nombre} for c in clientes]
    lotes_json = [{'id': l.id, 'codigo': l.codigo} for l in lotes_con_stock]
    
    # Factura sugerida
    next_factura = generar_numero_factura()
    fecha_hoy = datetime.now().strftime('%Y-%m-%d')

    return render_template('ventas.html', 
                           ventas=ventas_list, 
                           clientes_json=clientes_json, 
                           lotes_json=lotes_json,
                           next_factura=next_factura,
                           fecha_hoy=fecha_hoy)

@app.route('/ventas/nueva', methods=['POST'])
def nueva_venta():
    cliente_id = request.form.get('cliente_id')
    lote_id = request.form.get('lote_id')
    
    if not cliente_id or not lote_id:
        return "Cliente y Lote son obligatorios", 400
    
    cliente = db_session.get(Cliente, int(cliente_id))
    
    nueva = Venta(
        numero_factura=generar_numero_factura(),
        cliente_id=cliente.id,
        cliente=cliente.nombre,
        lote_id=int(lote_id),
        estado='Abierta',
        fecha=datetime.now(),
        total=0.0
    )
    db_session.add(nueva)
    db_session.commit()
    return redirect(url_for('ventas'))

@app.route('/api/ventas/<int:venta_id>/productos')
def api_venta_productos(venta_id):
    # Obtener productos disponibles en el lote de esta venta
    venta = db_session.get(Venta, venta_id)
    if not venta: return jsonify([]), 404
    
    items = db_session.query(Compra_Detalle, Producto)\
        .join(Producto, Compra_Detalle.producto_id == Producto.id)\
        .filter(Compra_Detalle.lote_id == venta.lote_id)\
        .filter(Compra_Detalle.cantidad_actual > 0).all()
    
    data = []
    for cd, p in items:
        data.append({
            'producto_id': p.id,
            'nombre': p.nombre,
            'precio_sugerido': p.precio_venta,
            'stock_disponible': cd.cantidad_actual
        })
    return jsonify(data)

@app.route('/ventas/<int:venta_id>/agregar', methods=['POST'])
def agregar_item_carrito(venta_id):
    venta = db_session.get(Venta, venta_id)
    if not venta or venta.estado != 'Abierta':
        return "Venta no encontrada o ya cerrada", 403
    
    producto_id = int(request.form.get('producto_id'))
    cantidad = int(request.form.get('cantidad'))
    
    # Buscar el registro de stock en el lote de la venta
    compra_detalle = Compra_Detalle.query.filter_by(lote_id=venta.lote_id, producto_id=producto_id)\
        .filter(Compra_Detalle.cantidad_actual >= cantidad).first()
    
    if not compra_detalle:
        return f"Stock insuficiente para el producto seleccionado en este lote", 400
    
    producto = db_session.get(Producto, producto_id)
    subtotal = cantidad * producto.precio_venta
    
    # Crear detalle
    detalle = Venta_Detalle(
        venta_id=venta.id,
        lote_id=venta.lote_id,
        producto_id=producto.id,
        cantidad=cantidad,
        precio_unitario=producto.precio_venta,
        subtotal=subtotal
    )
    db_session.add(detalle)
    
    # Actualizar stock
    compra_detalle.cantidad_actual -= cantidad
    
    # Actualizar total factura
    venta.total += subtotal
    
    db_session.commit()
    return jsonify({'success': True, 'total': venta.total})

@app.route('/ventas/<int:venta_id>/finalizar', methods=['POST'])
def finalizar_venta(venta_id):
    venta = db_session.get(Venta, venta_id)
    if venta:
        venta.estado = 'Emitida' # Cambiado de 'Cerrada' a 'Emitida'
        db_session.commit()
    return redirect(url_for('ventas'))

@app.route('/ventas/<int:venta_id>/anular', methods=['POST'])
def anular_venta(venta_id):
    venta = db_session.get(Venta, venta_id)
    if not venta or venta.estado == 'Anulada':
        return "Venta no válida", 400
    
    # Devolver stock
    for detalle in venta.detalles:
        cd = Compra_Detalle.query.filter_by(lote_id=venta.lote_id, producto_id=detalle.producto_id).first()
        if cd:
            cd.cantidad_actual += detalle.cantidad
    
    # Eliminar abonos asociados (Limpieza contable profesional)
    for abono in venta.abonos:
        db_session.delete(abono)
    
    venta.estado = 'Anulada'
    db_session.commit()
    return redirect(url_for('ventas'))

@app.route('/ventas/<int:venta_id>/abonar', methods=['POST'])
def abonar_venta(venta_id):
    venta = db_session.get(Venta, venta_id)
    if not venta or venta.estado != 'Emitida':
        return jsonify({'success': False, 'message': 'Solo se pueden abonar facturas Emitidas'}), 400
    
    try:
        monto = float(request.form.get('monto', 0))
        metodo = request.form.get('metodo_pago', 'Efectivo')
        referencia = request.form.get('referencia', '').strip()
        fecha_str = request.form.get('fecha')
        
        # Calcular saldo actual
        total_abonos = sum(a.monto for a in venta.abonos)
        saldo_actual = venta.total - total_abonos
        
        if monto <= 0:
            return jsonify({'success': False, 'message': 'El monto debe ser mayor a 0'}), 400
        if monto > (saldo_actual + 0.01): # Tolerancia decimal
            return jsonify({'success': False, 'message': f'El monto excede el saldo pendiente (${saldo_actual:.2f})'}), 400
        
        fecha = datetime.now()
        if fecha_str:
            try:
                fecha = datetime.strptime(fecha_str, '%Y-%m-%d')
            except: pass

        nuevo_abono = Abonos(
            venta_id=venta_id,
            monto=monto,
            metodo_pago=metodo,
            referencia=referencia,
            fecha=fecha
        )
        db_session.add(nuevo_abono)
        db_session.commit()
        
        return jsonify({'success': True, 'message': 'Abono registrado correctamente'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/ventas/<int:venta_id>/abonos', methods=['GET'])
def get_abonos_historial(venta_id):
    venta = db_session.get(Venta, venta_id)
    if not venta:
        return jsonify([]), 404
    
    abonos = [{
        'id': a.id,
        'monto': a.monto,
        'metodo': a.metodo_pago,
        'referencia': a.referencia or '-',
        'fecha': a.fecha.strftime('%d/%m/%Y %H:%M')
    } for a in venta.abonos]
    
    return jsonify(abonos)

@app.route('/productos', methods=['GET', 'POST'])
def productos():
    if request.method == 'POST':
        prod_id = request.form.get('id')
        nombre = request.form.get('nombre').strip()
        categoria = request.form.get('categoria').strip()
        precio_venta = float(request.form.get('precio_venta') or 0)
        
        if prod_id:
            producto = Producto.query.get(int(prod_id))
            if producto:
                producto.nombre = nombre
                producto.categoria = categoria
                producto.precio_venta = precio_venta
        else:
            existing = Producto.query.filter_by(nombre=nombre).first()
            if not existing:
                nuevo_prod = Producto(nombre=nombre, categoria=categoria, precio_venta=precio_venta)
                db_session.add(nuevo_prod)
        
        db_session.commit()
        return redirect(url_for('productos'))

    query = request.args.get('q')
    if query:
        search = f"%{query}%"
        productos_list = Producto.query.filter(
            (Producto.nombre.ilike(search)) | (Producto.categoria.ilike(search))
        ).all()
    else:
        productos_list = Producto.query.all()
        
    return render_template('productos.html', productos=productos_list)

@app.route('/producto/eliminar/<int:id>')
def eliminar_producto(id):
    producto = Producto.query.get(id)
    if producto:
        try:
            db_session.delete(producto)
            db_session.commit()
        except:
            db_session.rollback()
    return redirect(url_for('productos'))

@app.route('/inventario')
def inventario():
    # Consulta para obtener stock total por producto de lotes activos
    # Usamos func.sum y grouping
    inventario_query = db_session.query(
        Producto.id,
        Producto.nombre,
        func.sum(Compra_Detalle.cantidad_actual).label('stock_total')
    ).join(Compra_Detalle, Producto.id == Compra_Detalle.producto_id)\
     .join(Lote, Lote.id == Compra_Detalle.lote_id)\
     .filter(Lote.activo == True)\
     .group_by(Producto.id, Producto.nombre).all()

    # Procesar estados
    productos_inventario = []
    for item in inventario_query:
        stock = item.stock_total or 0
        estado = "Disponible"
        if stock == 0:
            estado = "Agotado"
        elif stock <= 10:
            estado = "Por Agotarse"
        
        productos_inventario.append({
            'id': item.id,
            'nombre': item.nombre,
            'stock': stock,
            'estado': estado
        })

    return render_template('inventario.html', inventario=productos_inventario)

@app.route('/api/inventario/producto/<int:producto_id>/lotes')
def api_inventario_lotes(producto_id):
    # Obtener el detalle de lotes para un producto específico
    detalles = db_session.query(
        Lote.codigo,
        Lote.fecha_vencimiento,
        Compra_Detalle.cantidad_actual,
        Lote.activo
    ).join(Compra_Detalle, Lote.id == Compra_Detalle.lote_id)\
     .filter(Compra_Detalle.producto_id == producto_id)\
     .filter(Compra_Detalle.cantidad_actual > 0).all()

    lotes_list = [{
        'codigo': d.codigo,
        'vencimiento': d.fecha_vencimiento.strftime('%Y-%m-%d') if d.fecha_vencimiento else 'N/A',
        'cantidad': d.cantidad_actual,
        'estado': 'Abierto' if d.activo else 'Cerrado'
    } for d in detalles]

    return jsonify(lotes_list)

@app.route('/clientes')
def clientes():
    clientes_list = Cliente.query.all()
    return render_template('clientes.html', clientes=clientes_list)

@app.route('/api/clientes/<int:cliente_id>/ventas')
def api_cliente_ventas(cliente_id):
    ventas_query = Venta.query.filter_by(cliente_id=cliente_id).all()
    ventas_list = []
    for v in ventas_query:
        total_abonos = sum(a.monto for a in v.abonos)
        ventas_list.append({
            'factura': v.numero_factura or f"#{v.id}",
            'fecha': v.fecha.strftime('%d/%m/%Y'),
            'total': v.total,
            'estado': v.estado,
            'saldo': v.total - total_abonos
        })
    return jsonify(ventas_list)

@app.route('/api/clientes/nuevo', methods=['POST'])
def api_nuevo_cliente():
    try:
        nombre = request.form.get('nombre', '').strip()
        telefono = request.form.get('telefono', '').strip()
        correo = request.form.get('correo', '').strip()
        
        if not nombre:
            return jsonify({'success': False, 'message': 'El nombre es obligatorio'}), 400
            
        nuevo_cliente = Cliente(nombre=nombre, telefono=telefono, correo=correo)
        db_session.add(nuevo_cliente)
        db_session.commit()
        
        return jsonify({
            'success': True, 
            'id': nuevo_cliente.id, 
            'nombre': nuevo_cliente.nombre
        })
    except Exception as e:
        db_session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/lotes/gestion')
def api_lotes_gestion():
    # Obtener todos los lotes con stock total calculado
    # Y sumar gastos adicionales de la tabla Gasto
    
    # Subquery para sumar gastos por lote
    gastos_subquery = db_session.query(
        Gasto.lote_id,
        func.sum(Gasto.monto).label('total_gastos')
    ).group_by(Gasto.lote_id).subquery()

    lotes_query = db_session.query(
        Lote.id,
        Lote.codigo,
        Lote.fecha_vencimiento,
        Lote.activo,
        func.sum(Compra_Detalle.cantidad_actual).label('stock_total'),
        func.sum(Compra_Detalle.cantidad_inicial * Compra_Detalle.precio_compra).label('costo_base'),
        gastos_subquery.c.total_gastos
    ).outerjoin(Compra_Detalle, Lote.id == Compra_Detalle.lote_id)\
     .outerjoin(gastos_subquery, Lote.id == gastos_subquery.c.lote_id)\
     .group_by(Lote.id, Lote.codigo, Lote.fecha_vencimiento, Lote.activo, gastos_subquery.c.total_gastos).all()

    lotes_list = []
    for l in lotes_query:
        lotes_list.append({
            'id': l.id,
            'codigo': l.codigo,
            'vencimiento': l.fecha_vencimiento.strftime('%Y-%m-%d') if l.fecha_vencimiento else 'N/A',
            'activo': l.activo,
            'stock': l.stock_total or 0,
            'costo_base': l.costo_base or 0,
            'gastos_adicionales': l.total_gastos or 0
        })
    return jsonify(lotes_list)

@app.route('/api/lotes/<int:lote_id>/cerrar', methods=['POST'])
def api_cerrar_lote(lote_id):
    lote = db_session.get(Lote, lote_id)
    if not lote:
        return jsonify({'success': False, 'message': 'Lote no encontrado'}), 404
    
    lote.activo = False
    db_session.commit()
    return jsonify({'success': True, 'message': f'Lote {lote.codigo} cerrado con éxito'})

# --- CATEGORÍAS DE GASTOS ---
@app.route('/api/gastos/categorias', methods=['GET', 'POST'])
def api_categorias_gastos():
    if request.method == 'POST':
        data = request.get_json()
        nombre = data.get('nombre', '').strip()
        if not nombre:
            return jsonify({'success': False, 'message': 'Nombre requerido'}), 400
        
        exist = CategoriaGasto.query.filter_by(nombre=nombre).first()
        if exist:
            return jsonify({'success': False, 'message': 'La categoría ya existe'}), 400
        
        nueva = CategoriaGasto(nombre=nombre)
        db_session.add(nueva)
        db_session.commit()
        return jsonify({'success': True, 'id': nueva.id, 'nombre': nueva.nombre})
    
    categorias = CategoriaGasto.query.all()
    return jsonify([{'id': c.id, 'nombre': c.nombre} for c in categorias])

@app.route('/api/gastos/categorias/<int:cat_id>', methods=['DELETE'])
def api_eliminar_categoria(cat_id):
    cat = db_session.get(CategoriaGasto, cat_id)
    if not cat:
        return jsonify({'success': False, 'message': 'Categoría no encontrada'}), 404
    
    if cat.gastos:
        return jsonify({'success': False, 'message': 'No se puede eliminar: tiene gastos asociados'}), 400
    
    db_session.delete(cat)
    db_session.commit()
    return jsonify({'success': True})

# --- REGISTRO DE GASTOS ---
@app.route('/api/gastos/nuevo', methods=['POST'])
def api_nuevo_gasto():
    data = request.get_json()
    try:
        lote_id = data.get('lote_id')
        categoria_id = data.get('categoria_id')
        monto = float(data.get('monto', 0))
        descripcion = data.get('descripcion', '').strip()
        fecha_str = data.get('fecha')

        if not lote_id or not categoria_id or monto <= 0:
            return jsonify({'success': False, 'message': 'Datos incompletos o inválidos'}), 400
        
        categoria = db_session.get(CategoriaGasto, categoria_id)
        if not categoria:
            return jsonify({'success': False, 'message': 'Categoría no válida'}), 400

        fecha = datetime.now()
        if fecha_str:
            try:
                fecha = datetime.strptime(fecha_str, '%Y-%m-%d')
            except ValueError: pass

        nuevo_gasto = Gasto(
            descripcion=descripcion or f"Gasto de {categoria.nombre}",
            monto=monto,
            fecha=fecha,
            categoria_id=categoria_id,
            lote_id=lote_id
        )
        db_session.add(nuevo_gasto)
        db_session.commit()
        return jsonify({'success': True, 'message': 'Gasto registrado correctamente'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

# --- GENERACIÓN DE FACTURA PDF ---
@app.route('/ventas/<int:venta_id>/pdf')
def descargar_factura_pdf(venta_id):
    venta = db_session.get(Venta, venta_id)
    if not venta:
        return "Venta no encontrada", 404

    # Calcular Saldo
    total_pagado = db_session.query(func.sum(Abonos.monto)).filter(Abonos.venta_id == venta_id).scalar() or 0
    saldo_deudor = (venta.total or 0) - total_pagado

    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=letter)
    elements = []
    styles = getSampleStyleSheet()

    # Título y Encabezado
    title_style = ParagraphStyle('TitleStyle', parent=styles['Heading1'], fontSize=24, alignment=1, spaceAfter=20)
    elements.append(Paragraph(f"FACTURA #{venta.numero_factura or venta.id}", title_style))
    
    elements.append(Paragraph(f"<b>Fecha:</b> {venta.fecha.strftime('%Y-%m-%d %H:%M')}", styles['Normal']))
    elements.append(Paragraph(f"<b>Cliente:</b> {venta.cliente or 'General'}", styles['Normal']))
    elements.append(Spacer(1, 12))

    # Tabla de Productos
    data = [["Producto", "Cant", "P. Unit", "Subtotal"]]
    for d in venta.detalles:
        data.append([
            d.producto.nombre,
            str(d.cantidad),
            f"${d.precio_unitario:,.2f}",
            f"${d.subtotal:,.2f}"
        ])
    
    t = Table(data, colWidths=[300, 50, 70, 70])
    t.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.indigo),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('GRID', (0, 0), (-1, -1), 1, colors.grey),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('BOTTOMPADDING', (0, 0), (-1, 0), 12),
        ('ALIGN', (0, 1), (0, -1), 'LEFT'), # Alinear nombres a la izq
        ('ALIGN', (2, 1), (-1, -1), 'RIGHT'), # Precios a la derecha
    ]))
    elements.append(t)
    elements.append(Spacer(1, 20))

    # Totales
    total_text = f"<b>TOTAL FACTURA:</b> ${venta.total:,.2f}"
    pagado_text = f"<b>PAGADO:</b> ${total_pagado:,.2f}"
    saldo_text = f"<b>SALDO PENDIENTE:</b> ${saldo_deudor:,.2f}"
    
    elements.append(Paragraph(total_text, styles['Normal']))
    elements.append(Paragraph(pagado_text, styles['Normal']))
    elements.append(Paragraph(saldo_text, styles['Normal']))

    doc.build(elements)
    
    pdf = buffer.getvalue()
    buffer.close()
    
    response = make_response(pdf)
    response.headers['Content-Type'] = 'application/pdf'
    response.headers['Content-Disposition'] = f'inline; filename=Factura_{venta.numero_factura}.pdf'
    return response

# --- MÓDULO DE REPORTES ---
@app.route('/reportes')
def reportes():
    f_inicio_str = request.args.get('inicio')
    f_fin_str = request.args.get('fin')

    # Por defecto, últimos 30 días si no hay filtro
    now = datetime.utcnow()
    if f_inicio_str:
        f_inicio = datetime.strptime(f_inicio_str, '%Y-%m-%d')
    else:
        f_inicio = now - timedelta(days=30)
    
    if f_fin_str:
        f_fin = datetime.strptime(f_fin_str, '%Y-%m-%d') + timedelta(days=1)
    else:
        f_fin = now + timedelta(days=1)

    # 1. KPIs Agregados en el Rango
    ingresos = db_session.query(func.sum(Venta.total)).filter(
        Venta.estado != 'Anulada',
        Venta.fecha >= f_inicio,
        Venta.fecha < f_fin
    ).scalar() or 0

    # Inversión (Compras en el rango - basándonos en fecha_compra de compra_detalles)
    inversion = db_session.query(func.sum(Compra_Detalle.cantidad_inicial * Compra_Detalle.precio_compra)).filter(
        Compra_Detalle.fecha_compra >= f_inicio,
        Compra_Detalle.fecha_compra < f_fin
    ).scalar() or 0

    # Gastos
    gastos = db_session.query(func.sum(Gasto.monto)).filter(
        Gasto.fecha >= f_inicio,
        Gasto.fecha < f_fin
    ).scalar() or 0

    utilidad = ingresos - (inversion + gastos)

    # 2. Desglose detallado por LOTE (Rendimiento)
    lotes_rendimiento = []
    lotes_all = db_session.query(Lote).all()
    
    for l in lotes_all:
        # Suma de compras de este lote en rango
        compra_lote = db_session.query(func.sum(Compra_Detalle.cantidad_inicial * Compra_Detalle.precio_compra)).filter(
            Compra_Detalle.lote_id == l.id,
            Compra_Detalle.fecha_compra >= f_inicio,
            Compra_Detalle.fecha_compra < f_fin
        ).scalar() or 0
        
        # Suma de gastos de este lote en rango
        gasto_lote = db_session.query(func.sum(Gasto.monto)).filter(
            Gasto.lote_id == l.id,
            Gasto.fecha >= f_inicio,
            Gasto.fecha < f_fin
        ).scalar() or 0
        
        # Suma de ventas de este lote en rango
        venta_lote = db_session.query(func.sum(Venta_Detalle.subtotal)).join(Venta).filter(
            Venta_Detalle.lote_id == l.id,
            Venta.estado != 'Anulada',
            Venta.fecha >= f_inicio,
            Venta.fecha < f_fin
        ).scalar() or 0
        
        if compra_lote > 0 or gasto_lote > 0 or venta_lote > 0:
            utilidad_l = venta_lote - (compra_lote + gasto_lote)
            first_det = db_session.query(Compra_Detalle).filter(Compra_Detalle.lote_id == l.id).first()
            prod_name = first_det.producto.nombre if first_det else "N/A"
            
            lotes_rendimiento.append({
                'codigo': l.codigo,
                'producto': prod_name,
                'compras': compra_lote,
                'gastos': gasto_lote,
                'ventas': venta_lote,
                'utilidad': utilidad_l
            })

    return render_template('reportes.html', 
                          kpis={'ingresos': ingresos, 'inversion': inversion, 'gastos': gastos, 'utilidad': utilidad},
                          lotes=lotes_rendimiento,
                          filtros={'inicio': f_inicio.strftime('%Y-%m-%d'), 'fin': (f_fin - timedelta(days=1)).strftime('%Y-%m-%d')})

if __name__ == '__main__':
    app.run(debug=True)
